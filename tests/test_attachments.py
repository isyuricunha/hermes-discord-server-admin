import io
import json
from email import policy
from email.parser import BytesParser
from unittest.mock import patch

import pytest
from conftest import _load_plugin_module


@pytest.fixture
def plugin(monkeypatch):
    p=_load_plugin_module()
    monkeypatch.setattr(p,"_get_bot_token",lambda:"fixture-token")
    monkeypatch.setattr(p,"_load_config",lambda:{})
    return p


def call(p,**args):
    return json.loads(p._channels_handler({"action":"send_message","channel_id":"2",**args}))


class Response(io.BytesIO):
    status=200


def test_multiple_files_have_matching_multipart_ids(plugin,tmp_path):
    a,b=tmp_path/"chart.png",tmp_path/"report.txt"
    a.write_bytes(b"image bytes")
    b.write_bytes(b"report bytes")
    with patch.object(plugin,"_urlopen",return_value=Response(b'{"id":"3","channel_id":"2"}')) as net:
        r=call(plugin,file_paths=[str(a),str(b)],embeds=[{"image":{"url":"attachment://chart.png"}}])
    assert r["success"]
    request=net.call_args.args[0]
    multipart=BytesParser(policy=policy.default).parsebytes(
        ("Content-Type: "+request.get_header("Content-type")+"\r\nMIME-Version: 1.0\r\n\r\n").encode()+request.data)
    parts=list(multipart.iter_parts())
    body=json.loads(parts[0].get_payload(decode=True))
    assert body["attachments"]==[{"id":0,"filename":"chart.png"},{"id":1,"filename":"report.txt"}]
    assert body["embeds"][0]["image"]["url"]=="attachment://chart.png"
    assert [p.get_param("name",header="content-disposition") for p in parts]==["payload_json","files[0]","files[1]"]
    assert [p.get_payload(decode=True) for p in parts[1:]]==[b"image bytes",b"report bytes"]
    net.assert_called_once()


def test_legacy_path_can_embed_local_image(plugin):
    with patch.object(plugin,"_discord_upload_file",return_value={"id":"3"}) as upload:
        assert call(plugin,file_path="chart.png",embeds=[{"image":{"url":"attachment://chart.png"}}])["success"]
        upload.assert_called_once()


def test_preview_does_not_open_files(plugin):
    with patch.object(plugin.os,"open") as op,patch.object(plugin,"_discord_request") as req,patch.object(plugin,"_urlopen") as net:
        r=call(plugin,file_paths=["missing.png","missing.txt"],embeds=[{"thumbnail":{"url":"attachment://missing.png"}}],dry_run=True)
    assert r["dry_run"]
    assert r["body"]["attachments"]==[{"id":0,"filename":"missing.png"},{"id":1,"filename":"missing.txt"}]
    op.assert_not_called();req.assert_not_called();net.assert_not_called()


@pytest.mark.parametrize("args",[
    {"file_paths":[]},{"file_paths":"a.png"},{"file_paths":[1]},
    {"file_paths":["a.png"]*11},{"file_path":"a.png","file_paths":["b.png"]},
    {"file_paths":["a/x.png","b/x.png"]},{"file_paths":["bad\nname.png"]},
    {"file_paths":["https://example.org/a.png"]},
    {"file_paths":["a.png"],"embeds":[{"image":{"url":"attachment://b.png"}}]},
    {"file_paths":["a.pdf"],"embeds":[{"image":{"url":"attachment://a.pdf"}}]},
    {"file_paths":["a.png"],"embeds":[{"title":"x","url":"attachment://a.png"}]},
    {"file_paths":["a.png"],"embeds":[{"image":{"url":"attachment://../a.png"}}]},
])
def test_invalid_inputs_are_offline(plugin,args):
    with patch.object(plugin.os,"open") as op,patch.object(plugin,"_urlopen") as net,patch.object(plugin,"_discord_request") as req:
        assert "error" in call(plugin,content="hello",**args)
    op.assert_not_called();net.assert_not_called();req.assert_not_called()


def test_total_budget_before_upload(plugin,tmp_path,monkeypatch):
    a,b=tmp_path/"a.txt",tmp_path/"b.txt"
    a.write_bytes(b"a"*6);b.write_bytes(b"b"*6)
    monkeypatch.setattr(plugin,"_MAX_UPLOAD_BYTES",8)
    monkeypatch.setattr(plugin,"_MAX_TOTAL_UPLOAD_BYTES",10)
    with patch.object(plugin,"_urlopen") as net:
        r=call(plugin,file_paths=[str(a),str(b)])
    assert r["error"] == "Combined attachments exceed the total upload cap."
    net.assert_not_called()


def test_every_file_obeys_upload_roots(plugin,tmp_path,monkeypatch):
    root=tmp_path/"allowed";root.mkdir()
    a,b=root/"a.txt",tmp_path/"b.txt"
    a.write_text("allowed");b.write_text("private")
    monkeypatch.setattr(plugin,"_load_config",lambda:{"upload_roots":[str(root)]})
    with patch.object(plugin,"_urlopen") as net:
        assert "upload_roots" in call(plugin,file_paths=[str(a),str(b)])["error"]
    net.assert_not_called()


def test_missing_second_file_prevents_all_uploads(plugin,tmp_path):
    a=tmp_path/"a.txt";a.write_text("hello")
    with patch.object(plugin,"_urlopen") as net:
        assert "error" in call(plugin,file_paths=[str(a),str(tmp_path/"missing.txt")])
    net.assert_not_called()


@pytest.mark.parametrize("action",["edit_message","create_thread"])
def test_unsupported_upload_actions_are_explicit(plugin,action):
    with patch.object(plugin,"_discord_request") as req:
        result=json.loads(plugin._channels_handler({"action":action,"channel_id":"2","message_id":"3","type":"text","name":"test","content":"hello","file_paths":["a.txt"],"dry_run":True}))
        assert "error" in result
        req.assert_not_called()
