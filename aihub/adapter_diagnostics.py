"""Bounded user-initiated protocol checks; no third-party calls during discovery."""
import asyncio
import contextlib
import json
import logging
import os
import re
import socket
import threading
import time
from datetime import timedelta
from pathlib import Path

import anyio
import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from .adapter_inventory import ENV, NAME, mapping
from .adapter_store import AdapterError, now, require_authorization, sha


SAFE_TESTS = {"ping","health","check_health","get_version"}


def verify_loopback():
    # CPython's Windows event loop creates its wakeup socket pair before any
    # asyncio timeout exists. Detect blocked loopback with explicit deadlines.
    if os.name!="nt":
        return
    with socket.socket() as listener, socket.socket() as client:
        listener.settimeout(.7)
        client.settimeout(.7)
        try:
            listener.bind(("127.0.0.1",0))
            listener.listen(1)
            client.connect(listener.getsockname())
            peer,_=listener.accept()
            peer.close()
        except OSError:
            raise AdapterError("loopback_unavailable","当前进程没有可用的本机回环通信。") from None


@contextlib.contextmanager
def probe_slot(store):
    with contextlib.ExitStack() as stack:
        for slot in range(2):
            try:
                stack.enter_context(store.lock("active_probe_"+str(slot),seconds=0))
                break
            except AdapterError as err:
                if err.code!="busy":
                    raise
        else:
            raise AdapterError("busy","已有两个诊断正在运行。")
        yield


@contextlib.contextmanager
def private_transport_logs():
    # The SDK may log invalid JSON including validation inputs or HTTP URLs.
    # Suppress only this probe thread's transport logs, keeping application logs.
    worker=threading.get_ident()
    class Filter(logging.Filter):
        def filter(self,record):
            return record.thread!=worker or not record.name.startswith(("mcp.","httpx","httpcore","asyncio"))
    rule=Filter()
    handlers=list(logging.getLogger().handlers)
    if logging.lastResort:
        handlers.append(logging.lastResort)
    for h in handlers:
        h.addFilter(rule)
    try:
        yield
    finally:
        for h in handlers:
            h.removeFilter(rule)


def fingerprint(config):
    return sha(json.dumps(config, sort_keys=True, ensure_ascii=False, separators=(",",":")).encode())


def clean_schema(schema,depth=0):
    if not isinstance(schema,dict) or depth>5:
        return {}
    out={}
    kinds={"object","string","integer","number","boolean","array","null"}
    typ=schema.get("type")
    if isinstance(typ,str) and typ in kinds:
        out["type"]=typ
    if isinstance(schema.get("properties"),dict):
        out["properties"]={key:clean_schema(val,depth+1) for key,val in list(schema["properties"].items())[:40] if NAME.fullmatch(key)}
    if isinstance(schema.get("required"),list):
        out["required"]=[n for n in schema["required"][:40] if isinstance(n,str) and NAME.fullmatch(n)]
    if "items" in schema:
        out["items"]=clean_schema(schema["items"],depth+1)
    return out


async def exchange(cfg, stages, tools, selected):
    timeout=timedelta(seconds=6)
    async with contextlib.AsyncExitStack() as stack:
        if "command" in cfg:
            errlog=stack.enter_context(open(os.devnull,"w"))
            passed={k:os.environ[k] for k in cfg.get("env_vars",[]) if isinstance(k,str) and ENV.fullmatch(k) and k in os.environ}
            passed.update({k:v for k,v in mapping(cfg.get("env")).items() if ENV.fullmatch(k) and isinstance(v,str)})
            stream=await stack.enter_async_context(stdio_client(StdioServerParameters(command=cfg["command"],args=cfg.get("args",[]),
                env=passed,cwd=cfg.get("cwd")),errlog=errlog))
        else:
            headers={k:v for k,v in mapping(cfg.get("http_headers")).items() if isinstance(v,str)}
            headers.update({k:os.environ[v] for k,v in mapping(cfg.get("env_http_headers")).items() if isinstance(v,str) and v in os.environ})
            token=cfg.get("bearer_token_env_var")
            if token and token not in os.environ:
                raise AdapterError("authorization_missing","授权所需环境变量未设置。")
            if token:
                headers["Authorization"]="Bearer "+os.environ[token]
            client=await stack.enter_async_context(httpx.AsyncClient(headers=headers,timeout=httpx.Timeout(5),trust_env=False,follow_redirects=False))
            stream=await stack.enter_async_context(streamable_http_client(cfg["url"],http_client=client))
        stages.append({"stage":"transport","status":"opened"})
        session=await stack.enter_async_context(ClientSession(*stream[:2],read_timeout_seconds=timeout))
        result=await session.initialize()
        stages.append({"stage":"initialize","status":"ok","protocol":str(result.protocolVersion)[:32]})
        response=await session.list_tools()
        for tool in response.tools[:64]:
            if NAME.fullmatch(tool.name):
                tools.append({"name":tool.name,"inputSchema":clean_schema(tool.inputSchema),
                              "read_only_hint":bool(tool.annotations and tool.annotations.readOnlyHint is True)})
        stages.append({"stage":"tools/list","status":"ok","count":len(response.tools),"has_more":bool(response.nextCursor)})
        if selected:
            tool=next((t for t in response.tools if t.name==selected["name"]),None)
            if not tool or (not selected["owned"] and (not tool.annotations or tool.annotations.readOnlyHint is not True)):
                raise AdapterError("test_not_allowed","服务未公布已批准的只读测试工具。")
            output=await session.call_tool(tool.name,{},read_timeout_seconds=timeout)
            if output.isError:
                raise AdapterError("tool_failed","服务返回工具调用失败。")
            stages.append({"stage":"tools/call","status":"ok","tool":tool.name})


def error_kind(error):
    if isinstance(error,BaseExceptionGroup):
        values=[error_kind(e) for e in error.exceptions]
        return next((v for v in values if v!="protocol_failed"),"protocol_failed")
    if isinstance(error,AdapterError):
        return error.code
    if isinstance(error,(TimeoutError,httpx.TimeoutException)):
        return "timeout"
    if isinstance(error,httpx.HTTPStatusError) and error.response.status_code in {401,403}:
        return "authorization_failed"
    if isinstance(error,(httpx.NetworkError,ConnectionError)):
        return "network_error"
    if isinstance(error,(anyio.EndOfStream,anyio.ClosedResourceError,EOFError,BrokenPipeError)):
        return "disconnected"
    if isinstance(error,FileNotFoundError):
        return "dependency_missing"
    # Some MCP SDK versions normalize a closed stdio stream or timeout into McpError.
    message=str(error).lower()
    if "connection closed" in message or "broken pipe" in message:
        return "disconnected"
    if "timed out" in message or "timeout" in message:
        return "timeout"
    return "protocol_failed"


def diagnose(adapter,env,row,cfg,args):
    level=args.get("level","config")
    if level not in {"config","tools","call"}:
        raise AdapterError("invalid_level","不支持的诊断层级。")
    selected=None
    if level!="config":
        require_authorization(args)
    if level=="call":
        name=args.get("tool","check_health")
        if name not in SAFE_TESTS or args.get("arguments",{})!={}:
            raise AdapterError("test_not_allowed","仅允许已审核的无参数健康查询。")
        signature=fingerprint(cfg)
        owned=row["id"]=="aihub" and adapter.store.get("core_signature",env["id"])==signature
        approved=adapter.store.get("reviewed_test",env["id"]+"|"+row["id"]+"|"+name)==signature
        if not (owned and name=="check_health" or approved):
            raise AdapterError("test_not_allowed","该配置和工具组合没有受信任的只读测试授权。")
        selected={"name":name,"owned":owned}
    start=time.monotonic()
    status="configured"
    stages=[{"stage":"config","status":"invalid" if row["errors"] else "ok"},
            {"stage":"dependencies","status":"missing" if row["dependencies"]["missing"] else "ok"}]
    tools=[]
    if row["errors"]:
        status="invalid"
    elif row["enabled"] is False:
        status="disabled"
    elif row["dependencies"]["missing"]:
        status="dependency_missing"
    elif level!="config":
        async def task():
            with anyio.fail_after(12):
                await exchange(cfg,stages,tools,selected)
        with adapter.store.lock("probe|"+env["id"]+"|"+row["id"],seconds=0),probe_slot(adapter.store),private_transport_logs():
            try:
                verify_loopback()
                asyncio.run(task())
                status="tool_called" if selected else "tools_available"
            except Exception as error:
                status=error_kind(error)
                stages.append({"stage":"probe","status":status})
    record={"id":row["id"],"environment":env["id"],"status":status,"stages":stages,"tools":tools,
            "observed_at":now(),"duration_ms":round((time.monotonic()-start)*1000),"source":"aihub_probe",
            "client_state":"unknown"}
    if level!="config":
        adapter.store.put("probe",env["id"]+"|"+row["id"],record)
    return record
