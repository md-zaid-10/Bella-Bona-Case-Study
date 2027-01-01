"""Stand-in for the Gemini Live service. Speaks the same protocol, with a scripted agent. Used only by the tests."""
import base64
import json
import math
import re
import struct
import threading

from websockets.sync.server import serve

received: list[dict] = []
uris: list[str] = []
refuse = False


def tone(seconds=0.4, hz=330) -> str:
    n = int(24000 * seconds)
    return base64.b64encode(b"".join(struct.pack("<h", int(6000 * math.sin(2 * math.pi * hz * i / 24000))) for i in range(n))).decode()


def _talk(ws, text, end=True, seconds=0.4):
    ws.send(json.dumps({"serverContent": {"outputTranscription": {"text": text}}}))
    ws.send(json.dumps({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": tone(seconds)}}]}}}))
    if end:
        ws.send(json.dumps({"serverContent": {"turnComplete": True}}))


def _tool(ws, name, args):
    ws.send(json.dumps({"toolCall": {"functionCalls": [{"id": name, "name": name, "args": args}]}}))


def _session(ws):
    setup = json.loads(ws.recv())
    received.append(setup)
    if refuse:
        ws.close(1011, "quota exceeded")
        return
    ws.send(json.dumps({"setupComplete": {}}))
    slot = re.search(r"\d{4}-\d\d-\d\d \d\d:\d\d", json.dumps(setup))[0]
    chunks = 0
    for raw in ws:
        m = {re.sub(r"_(\w)", lambda x: x[1].upper(), k): v for k, v in json.loads(raw).items()}  # the SDK mixes both spellings
        received.append(m)
        if "realtimeInput" in m:
            chunks += 1
            if chunks == 3:  # pretend the person spoke
                ws.send(json.dumps({"serverContent": {"interrupted": True}}))
                ws.send(json.dumps({"serverContent": {"inputTranscription": {"text": "We already "}}}))
                ws.send(json.dumps({"serverContent": {"inputTranscription": {"text": "have a canteen."}}}))
                _tool(ws, "log_objection", {"kind": "canteen"})
                _talk(ws, "That is valuable. On which days does it not work?")
        elif "clientContent" in m:
            text = m["clientContent"]["turns"][0]["parts"][0]["text"]
            if "phone is answered" in text:
                _talk(ws, "Hello, I am an AI assistant from Bella&Bona. ", end=False)
                _talk(ws, "This call is recorded, is that fine?")
            elif "expensive" in text:
                _tool(ws, "log_facts", {"headcount_on_site": "120"})
                _talk(ws, "You choose the subsidy. Would a free tasting help?")
            elif "bad slot" in text:
                _tool(ws, "book_appointment", {"kind": "tasting", "slot": "2020-01-01 03:00"})
            elif "yes" in text:
                _tool(ws, "book_appointment", {"kind": "tasting", "slot": slot})
        elif "toolResponse" in m:
            for r in m["toolResponse"].get("functionResponses") or m["toolResponse"]["function_responses"]:
                if r["name"] == "book_appointment":
                    if r["response"].get("ok"):
                        _talk(ws, "Your tasting is booked. Goodbye.", end=False, seconds=0.8)
                        _tool(ws, "end_call", {})
                        ws.send(json.dumps({"serverContent": {"turnComplete": True}}))
                    else:
                        _talk(ws, "That time is not available.")


def start(port=8765) -> None:
    """Runs the stand-in and points the Google SDK to it."""
    from google.genai import live
    from websockets.asyncio.client import connect
    server = serve(_session, "127.0.0.1", port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    def to_stand_in(uri, additional_headers=None, **_):
        uris.append(uri)
        return connect(f"ws://127.0.0.1:{port}")
    live.ws_connect = to_stand_in
