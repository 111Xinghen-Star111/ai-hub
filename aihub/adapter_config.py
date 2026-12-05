"""Field-scoped patches; snapshots never copy a client's complete TOML or auth files."""
import base64
import ctypes
import json
import os
from collections.abc import Mapping

import tomlkit

from .adapter_inventory import mapping
from .adapter_store import AdapterError


def state(value, exists=True):
    return {"exists":exists,"value":value.unwrap() if hasattr(value,"unwrap") else value}


def spec(kind,id_,field,desired,path=None):
    return {"kind":kind,"id":id_,"field":field,"path":path,"desired":desired}


def point(doc, op, create=False):
    if op["kind"]=="mcp":
        if op.get("plugin"):
            table=doc
            for key in ("plugins",op["plugin"],"mcp_servers",op["server"]):
                if key not in table and create:
                    table[key]=tomlkit.table()
                table=table.get(key)
                if table is None:
                    return None,"enabled"
                if not isinstance(table,Mapping):
                    raise AdapterError("invalid_config","插件 MCP 配置表无效。")
            return table,"enabled"
        servers=doc.get("mcp_servers")
        if servers is None and create:
            doc["mcp_servers"]=tomlkit.table()
            servers=doc["mcp_servers"]
        if servers is not None and not isinstance(servers,Mapping):
            raise AdapterError("invalid_config","mcp_servers 配置表无效。")
        if op["field"]=="section":
            return servers,op["id"]
        entry=servers.get(op["id"]) if servers is not None else None
        if entry is None and create:
            servers[op["id"]]=tomlkit.table()
            entry=servers[op["id"]]
        return entry,op["field"]
    skills=doc.get("skills")
    if skills is None and create:
        doc["skills"]=tomlkit.table()
        skills=doc["skills"]
    if skills is not None and not isinstance(skills,Mapping):
        raise AdapterError("invalid_config","skills 配置表无效。")
    entries=skills.get("config") if skills is not None else None
    if entries is None and create:
        skills["config"]=tomlkit.aot()
        entries=skills["config"]
    if entries is not None and not isinstance(entries,list):
        raise AdapterError("invalid_config","skills.config 配置无效。")
    matches=[v for v in (entries or []) if os.path.normcase(str(mapping(v).get("path","")))==os.path.normcase(op["path"])]
    if len(matches)>1:
        raise AdapterError("config_conflict","同一 Skill 包含重复的配置行。")
    if not matches and create:
        if isinstance(entries,tomlkit.items.AoT):
            item=tomlkit.table()
        else:
            item=tomlkit.inline_table()
        item["path"]=op["path"]
        entries.append(item)
        matches=[entries[-1]]
    return (matches[0] if matches else None),"enabled"


def current(doc, op):
    table,key=point(doc,op)
    if table is not None and not isinstance(table,Mapping):
        raise AdapterError("invalid_config","目标资源配置不是表。")
    if table is not None and key in table:
        return state(table[key])
    return state(None,False)


def patch(doc,op):
    enabled=op["desired"]["exists"]
    table,key=point(doc,op,enabled)
    if enabled:
        if table is None or not isinstance(table,Mapping):
            raise AdapterError("invalid_config","无法编辑目标资源配置。")
        table[key]=op["desired"]["value"]
    elif table is not None and key in table:
        del table[key]
        if op["kind"]=="skill" and set(table)=={"path"}:
            entries=doc["skills"]["config"]
            entries.remove(table)
            if not len(entries):
                del doc["skills"]["config"]
                if not len(doc["skills"]):
                    del doc["skills"]
        if op.get("plugin") and not table:
            plugins=doc["plugins"]
            plugin=plugins[op["plugin"]]
            servers=plugin["mcp_servers"]
            del servers[op["server"]]
            if not servers:
                del plugin["mcp_servers"]
            if not plugin:
                del plugins[op["plugin"]]
            if not plugins:
                del doc["plugins"]
        elif op["kind"]=="mcp" and op["field"]!="section" and not table:
            del doc["mcp_servers"][op["id"]]


def apply(doc,ops):
    inverse=[]
    for op in ops:
        original=current(doc,op)
        if original==op["desired"]:
            continue
        inverse.append(dict(op,desired=original))
        patch(doc,op)
    return list(reversed(inverse))


class Blob(ctypes.Structure):
    _fields_=[("cbData",ctypes.c_uint32),("pbData",ctypes.c_void_p)]


def _dpapi(data,protect):
    from ctypes import wintypes
    source=ctypes.create_string_buffer(data)
    inp,out=Blob(len(data),ctypes.cast(source,ctypes.c_void_p)),Blob()
    dll=ctypes.WinDLL("crypt32",use_last_error=True)
    fn=dll.CryptProtectData if protect else dll.CryptUnprotectData
    fn.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    fn.restype=wintypes.BOOL
    if not fn(ctypes.byref(inp),None,None,None,None,1,ctypes.byref(out)):
        raise AdapterError("snapshot_unavailable","无法使用当前 Windows 用户的安全存储保护快照。")
    try:
        return ctypes.string_at(out.pbData,out.cbData)
    finally:
        kernel=ctypes.WinDLL("kernel32")
        kernel.LocalFree.argtypes=[ctypes.c_void_p]
        kernel.LocalFree(out.pbData)


def private_ops(ops):
    # Plain boolean switches contain no credentials. MCP command/endpoint history
    # can, even when a user gave a positional argument an innocuous-looking name.
    if all(o["field"]=="enabled" for o in ops):
        return {"switches":ops}
    if os.name!="nt":
        raise AdapterError("snapshot_unavailable","此平台没有已实现的加密配置历史存储。")
    encrypted=_dpapi(json.dumps(ops,ensure_ascii=False).encode(), True)
    return {"win_dpapi":base64.b64encode(encrypted).decode()}


def open_ops(record):
    if "switches" in record:
        return record["switches"]
    return json.loads(_dpapi(base64.b64decode(record["win_dpapi"],validate=True),False))
