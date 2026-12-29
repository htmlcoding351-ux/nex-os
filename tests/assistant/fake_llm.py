# Fake OpenAI-compatible server: records requests so we can see which tools Hermes exposes.
import http.server,json,sys,time
LOG=sys.argv[2]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_GET(s):
        b=json.dumps({"object":"list","data":[{"id":"fake","object":"model","context_length":131072}]}).encode()
        s.send_response(200);s.send_header("content-type","application/json");s.send_header("content-length",str(len(b)));s.end_headers();s.wfile.write(b)
    def do_POST(s):
        d=json.loads(s.rfile.read(int(s.headers.get("content-length",0))) or b"{}")
        open(LOG,"a").write(json.dumps({"path":s.path,"key":s.headers.get("authorization",""),"tools":[t["function"]["name"] for t in d.get("tools",[]) or []],"last":str(d.get("messages",[{}])[-1])[:3000]})+"\n")
        txt="Jawaban uji dari model palsu.\n```bash\necho nex-ok\n```"
        if d.get("stream"):
            s.send_response(200);s.send_header("content-type","text/event-stream");s.end_headers()
            for c in ({"role":"assistant","content":txt},{}):
                s.wfile.write(("data: "+json.dumps({"id":"x","object":"chat.completion.chunk","created":1,"model":"fake","choices":[{"index":0,"delta":c,"finish_reason":None if c else "stop"}]})+"\n\n").encode())
            s.wfile.write(b"data: [DONE]\n\n")
        else:
            b=json.dumps({"id":"x","object":"chat.completion","created":1,"model":"fake","choices":[{"index":0,"message":{"role":"assistant","content":txt},"finish_reason":"stop"}],"usage":{"prompt_tokens":1,"completion_tokens":1,"total_tokens":2}}).encode()
            s.send_response(200);s.send_header("content-type","application/json");s.send_header("content-length",str(len(b)));s.end_headers();s.wfile.write(b)
http.server.ThreadingHTTPServer(("127.0.0.1",int(sys.argv[1])),H).serve_forever()
