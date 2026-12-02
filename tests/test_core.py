import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ae_mcp import apiindex, bridge, render


def test_overview_lists_classes_and_guides():
    text = apiindex.search("")
    assert "CompItem" in text and "guide:es3" in text


def test_class_name_returns_whole_block():
    text = apiindex.search("TextDocument")
    assert text.startswith("## TextDocument")
    assert "td.fontSize" in text


def test_guide_lookup():
    assert "ADBE Vector Group" in apiindex.search("guide:shapes")
    assert "ADBE Vector Group" in apiindex.search("shapes")


@pytest.mark.parametrize("query,expected", [
    ("add solid layer", "addSolid"),
    ("keyframe ease", "KeyframeEase"),
    ("render queue output module template", "applyTemplate"),
    ("track matte", "setTrackMatte"),
    ("import image sequence", "ImportOptions"),
])
def test_keyword_search(query, expected):
    assert expected in apiindex.search(query)


def test_no_match_falls_back_to_overview():
    assert "No match" in apiindex.search("zzzqqq")


def test_running_apps_parses_ps():
    ps = (
        "/Applications/Adobe After Effects 2026/Adobe After Effects 2026.app/Contents/MacOS/After Effects\n"
        "/Applications/Adobe After Effects 2026/Adobe After Effects 2026.app/Contents/MacOS/crashpad_handler --x\n"
        "/usr/bin/other\n"
    )
    apps = bridge.running_apps(ps)
    assert [a.name for a in apps] == ["Adobe After Effects 2026"]
    assert str(apps[0].aerender) == "/Applications/Adobe After Effects 2026/aerender"


def test_build_script_escapes_code_and_is_ascii():
    code = 'var s = "café __AE_MCP_OUT_PATH__ \\u2028"; result = s;'
    js = bridge.build_script(code, "/tmp/x.json", "my undo")
    js.encode("ascii")
    assert '"/tmp/x.json"' in js
    assert '"my undo"' in js
    assert "__AE_MCP_CODE__" not in js
    # the placeholder text inside the agent's code stays inside the code string
    assert js.count('"/tmp/x.json"') == 1


def test_build_script_without_undo():
    assert "var __undoName = null;" in bridge.build_script("1", "/tmp/x.json", None)


def test_render_command():
    cmd = render.build_command(Path("/AE/aerender"), "/p.aep", "Main", "/out/a.mov", "Best Settings", "H.264", 0, 10)
    assert cmd == ["/AE/aerender", "-project", "/p.aep", "-comp", "Main", "-output", "/out/a.mov",
                   "-RStemplate", "Best Settings", "-OMtemplate", "H.264", "-s", "0", "-e", "10"]
    with pytest.raises(ValueError):
        render.build_command(Path("/AE/aerender"), "/p.aep", None, "/out/a.mov")


# --- run the real runtime.jsx under node with a tiny fake After Effects ---

FAKE_AE = r"""
function File(p){ this.fsName=p; this.exists=true; this.encoding=''; }
File.prototype.open=function(){ this._buf=''; return true; };
File.prototype.write=function(s){ this._buf+=s; };
File.prototype.close=function(){ require('fs').writeFileSync(this.fsName, this._buf); };
function Folder(p){ this.fsName=p; }
var PropertyType={PROPERTY:6212,INDEXED_GROUP:6213,NAMED_GROUP:6214};
var PropertyValueType={NO_VALUE:6412,CUSTOM_VALUE:6419,OneD:6417};
function CompItem(name){ this.name=name; this.id=7; this.typeName='Composition'; this.width=1920; this.height=1080; this.duration=10; this.frameRate=24; this.numLayers=1; this.reflect={name:'CompItem'}; }
var undo=[];
var comp=new CompItem('Main');
var layer={reflect:{name:'AVLayer'}, index:1, name:'BG', containingComp:comp, inPoint:0, outPoint:10};
var app={version:'26.2', project:{numItems:1, item:function(i){return comp;}, activeItem:comp},
  beginUndoGroup:function(n){undo.push('begin:'+n);}, endUndoGroup:function(){undo.push('end');}};
"""


def _run_node(tmp_path, code, undo="ae-mcp"):
    out = tmp_path / "out.json"
    js = FAKE_AE + bridge.build_script(code, str(out), undo) + "\nrequire('fs').writeFileSync(" + json.dumps(str(tmp_path / 'undo.json')) + ", JSON.stringify(undo));"
    script = tmp_path / "run.js"
    script.write_text(js)
    subprocess.run(["node", str(script)], check=True, capture_output=True)
    return json.loads(out.read_text()), json.loads((tmp_path / "undo.json").read_text())


node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


@node
def test_runtime_last_expression(tmp_path):
    payload, undo = _run_node(tmp_path, "1 + 2")
    assert payload["ok"] and payload["result"] == 3
    assert undo == ["begin:ae-mcp", "end"]


@node
def test_runtime_result_variable_and_ae_refs(tmp_path):
    payload, _ = _run_node(tmp_path, "log('hi', {a: 1}); result = {comp: findComp('Main'), layer: layer, s: 'é\\n'};")
    assert payload["logs"] == ['hi {"a":1}']
    r = payload["result"]
    assert r["comp"]["_type"] == "CompItem" and r["comp"]["name"] == "Main" and r["comp"]["numLayers"] == 1
    assert r["layer"]["_type"] == "AVLayer" and r["layer"]["comp"] == "Main"
    assert r["s"] == "é\n"


@node
def test_runtime_top_level_return(tmp_path):
    payload, _ = _run_node(tmp_path, "var x = 5;\nreturn x * 2;")
    assert payload["ok"] and payload["result"] == 10


@node
def test_runtime_error(tmp_path):
    payload, undo = _run_node(tmp_path, "log('before'); throw new Error('boom');", undo=None)
    assert not payload["ok"]
    assert payload["error"]["message"] == "boom"
    assert payload["logs"] == ["before"]
    assert undo == []
