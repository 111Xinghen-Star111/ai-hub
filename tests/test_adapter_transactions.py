from pathlib import Path
import json
import tomllib
import pytest

from aihub.adapters import AdapterError, CodexAdapter


@pytest.fixture
def hub(tmp_path):
    return CodexAdapter(tmp_path / 'data')


def call(hub, action, **parameters):
    return hub.dispatch(action, parameters)


def home(hub):
    return Path(next(i['home'] for i in call(hub, 'adapter.environments')['items'] if i['id'] == 'isolated'))


def skill(root, name='local-demo'):
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'SKILL.md'
    path.write_text(f'---\nname: {name}\ndescription: Local test.\n---\n# {name}\n', encoding='utf-8')
    return path


def test_transaction_restart_conflict_snapshot_and_secret_boundary(hub):
    root = home(hub)
    config = root / 'config.toml'
    config.write_text('# preserved\n[unrelated]\nbanana = "private-marker"\n[mcp_servers.first]\ncommand="missing-test-command"\n[mcp_servers.first.env]\nTOKEN="fake-for-test-only"\n', encoding='utf-8')
    path = skill(root / 'skills')
    row = call(hub, 'skills.list')['items'][0]
    changes = [dict(kind='skill', id=row['id'], enabled=False),dict(kind='mcp', id='first', enabled=False)]
    plan = call(hub, 'adapter.plan', changes=changes)
    with pytest.raises(AdapterError):
        call(hub, 'adapter.commit', plan_id=plan['id'])
    other = CodexAdapter(hub.data)
    result = call(other, 'adapter.commit', plan_id=plan['id'], authorized=True, ack_shared=True)
    assert result['status'] == 'pending_reload'
    read = tomllib.loads(config.read_text(encoding='utf-8'))
    assert read['skills']['config'] == [{'path':str(path),'enabled':False}]
    assert read['mcp_servers']['first']['enabled'] is False
    assert '# preserved' in config.read_text(encoding='utf-8')
    public = [plan, result, call(hub,'adapter.snapshots'), call(hub,'mcp.get',id='first'), call(hub,'mcp.export',id='first'), call(hub,'adapter.export_managed')]
    assert 'private-marker' not in json.dumps(public) and 'fake-for-test-only' not in json.dumps(public)
    call(hub,'adapter.restore',snapshot_id=result['snapshot_id'],authorized=True,ack_shared=True)
    assert 'enabled' not in tomllib.loads(config.read_text())['mcp_servers']['first']
    assert path.exists()
    plan = call(hub, 'adapter.plan', changes=changes)
    config.write_text(config.read_text()+'\n# external\n')
    with pytest.raises(AdapterError, match='配置'):
        call(hub, 'adapter.commit', plan_id=plan['id'], authorized=True, ack_shared=True)
    assert 'external' in config.read_text()


def test_managed_whitelist_and_project_trust(hub, tmp_path):
    root = home(hub)
    (root/'config.toml').write_text('[mcp_servers.one]\ncommand="python"\n[mcp_servers.two]\ncommand="python"\n[mcp_servers.aihub]\ncommand="python"\n')
    with pytest.raises(AdapterError):
        call(hub,'adapter.plan',changes=[{'kind':'mcp','id':'aihub','enabled':False}])
    scope = [{'kind':'mcp','id':'one'}]
    plan = call(hub,'adapter.plan',changes=[],mode='whitelist',managed_scope=scope)
    assert [v['id'] for v in plan['changes']] == ['one']
    call(hub,'adapter.commit',plan_id=plan['id'],authorized=True,ack_shared=True)
    assert call(hub,'mcp.get',id='two')['enabled'] is True
    proj = tmp_path/'project'
    (proj/'.codex').mkdir(parents=True)
    (proj/'.git').mkdir()
    (proj/'.codex'/'config.toml').write_text('[mcp_servers.two]\nenabled=false\n')
    reg = call(hub,'adapter.environment.add',home=str(root),project=str(proj))
    assert call(hub,'mcp.get',environment=reg['id'],id='two')['enabled'] is True
    import tomlkit
    cfg = tomlkit.parse((root/'config.toml').read_text())
    cfg['projects']={str(proj):{'trust_level':'trusted'}}
    (root/'config.toml').write_text(tomlkit.dumps(cfg))
    assert call(hub,'mcp.get',environment=reg['id'],id='two')['enabled'] is False


def test_versioned_install_drift_and_undo(hub,tmp_path):
    source = skill(tmp_path/'source')
    source.parent.joinpath('references').mkdir()
    source.parent.joinpath('references','note.md').write_text('kept')
    result = call(hub,'skills.install',source=str(source),authorized=True)
    item = call(hub,'skills.get',id=result['id'])
    target = Path(item['path'])
    assert target.parent.joinpath('references','note.md').read_text() == 'kept'
    changed = item['content'] + '\n[missing](references/missing.md)\n'
    call(hub,'skills.edit',id=item['id'],content=changed,authorized=True)
    assert 'references/missing.md' in call(hub,'skills.get',id=item['id'])['dependencies']['missing']
    call(hub,'skills.rollback',id=item['id'],authorized=True)
    assert target.read_text() == source.read_text()
    target.write_text(changed)
    with pytest.raises(AdapterError):
        call(hub,'skills.uninstall',id=item['id'],authorized=True)
    assert target.exists()


def test_individual_switches_keep_plugin_files_and_siblings_untouched(hub):
    root = home(hub)
    config = root/'config.toml'
    config.write_text('[plugins."demo@local".mcp_servers.other]\nenabled=true\n')
    plugin = root/'plugins/cache/local/demo/1.0.0'
    first = skill(plugin/'skills', 'first')
    skill(plugin/'skills', 'other')
    manifest = plugin/'.mcp.json'
    original = json.dumps({'mcpServers':{name:{'url':'https://example.invalid/'+name} for name in ('first','other')}})
    manifest.write_text(original)
    cases = [('skill', 'skills', 'first'), ('mcp', 'mcp', 'first')]
    for kind, namespace, name in cases:
        items = call(hub, namespace+'.list')['items']
        row = next(item for item in items if item['name']==name)
        sibling = next(item for item in items if item['name']=='other')
        for desired in (False, True):
            plan = call(hub, 'adapter.plan', mode='single', changes=[dict(kind=kind,id=row['id'],enabled=desired)])
            assert [change['id'] for change in plan['changes']] == [row['id']]
            result = call(hub, 'adapter.commit', plan_id=plan['id'], authorized=True, ack_shared=True)
            updated = call(hub, namespace+'.get', id=row['id'])
            assert updated['enabled'] is desired and updated['client_state']=='pending_reload'
            assert call(hub, namespace+'.get', id=sibling['id'])['enabled'] is sibling['enabled']
            assert result['status']=='pending_reload'
    data = tomllib.loads(config.read_text())
    assert data['skills']['config']==[{'path':str(first),'enabled':True}]
    assert data['plugins']['demo@local']['mcp_servers']=={'other':{'enabled':True},'first':{'enabled':True}}
    assert manifest.read_text()==original


def test_individual_project_skill_uses_client_home_config(hub, tmp_path):
    root = home(hub)
    project = tmp_path/'project'
    skill(project/'.agents/skills')
    (project/'.codex').mkdir()
    project_config=project/'.codex/config.toml'
    project_config.write_text('# preserved\n')
    user_config=root/'config.toml'
    user_config.write_text('[projects.'+json.dumps(str(project))+']\ntrust_level="trusted"\n')
    env=call(hub,'adapter.environment.add',home=str(root),project=str(project))['id']
    row=call(hub,'skills.list',environment=env)['items'][0]
    plan=call(hub,'adapter.plan',environment=env,mode='single',changes=[dict(kind='skill',id=row['id'],enabled=False)])
    assert plan['config_path']==str(user_config)
    result=call(hub,'adapter.commit',plan_id=plan['id'],authorized=True,ack_shared=True)
    assert call(hub,'skills.get',environment=env,id=row['id'])['enabled'] is False
    assert tomllib.loads(user_config.read_text())['skills']['config'][0]['enabled'] is False
    assert project_config.read_text()=='# preserved\n'
    call(hub,'adapter.restore',snapshot_id=result['snapshot_id'],authorized=True,ack_shared=True)
    assert call(hub,'skills.get',environment=env,id=row['id'])['enabled'] is True


def test_diagnostic_default_has_no_execution_and_redacts(hub):
    root = home(hub)
    (root/'config.toml').write_text('[mcp_servers.demo]\ncommand="absent-executable"\nargs=["--token","never-reveal"]\n[mcp_servers.demo.env]\nPASSWORD="do-not-show"\n')
    details = call(hub,'mcp.get',id='demo')
    assert 'never-reveal' not in json.dumps(details) and 'do-not-show' not in json.dumps(details)
    result = call(hub,'mcp.diagnose',id='demo')
    assert result['status']=='dependency_missing'
    with pytest.raises(AdapterError):
        call(hub,'mcp.diagnose',id='demo',level='tools')
    with pytest.raises(AdapterError):
        call(hub,'mcp.diagnose',id='demo',level='call',tool='arbitrary',authorized=True)
