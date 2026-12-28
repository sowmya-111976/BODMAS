"""BODMAS server. Run: python server.py  then open http://localhost:5000"""
import json, math, re, sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE = Path(__file__).parent
DB = BASE / "bodmas.db"

def db(sql, args=()):
    con = sqlite3.connect(DB)
    with con:
        rows = con.execute(sql, args).fetchall()
    con.close()
    return rows

db("""CREATE TABLE IF NOT EXISTS history(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  expression TEXT NOT NULL,
  result TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('OK','ERROR')),
  created_at TEXT DEFAULT (datetime('now','localtime')))""")

def fmt(x):
    return f"{x:.10g}"

def show(t):
    return " ".join("-" if v == "neg" else fmt(v) if isinstance(v, float) else v for v in t)

def tokenize(s):
    s = s.translate(str.maketrans("[]{}×÷−", "()()*/-"))
    if not re.fullmatch(r"(?:\s|\d+(?:\.\d*)?|\.\d+|[-+*/^()])+", s):
        raise ValueError("Use only numbers, + - * / ^ and brackets")
    out = []
    for p in re.findall(r"\d+(?:\.\d*)?|\.\d+|[-+*/^()]", s):
        unary = not out or out[-1] in ("+", "-", "*", "/", "^", "(", "neg")
        if p[0].isdigit() or p[0] == ".":
            out.append(float(p))
        elif p == "-" and unary:
            out.append("neg")
        elif not (p == "+" and unary):
            out.append(p)
    return out

def apply(a, op, b):
    if op == "/" and b == 0:
        raise ValueError("Cannot divide by zero")
    r = {"+": lambda: a + b, "-": lambda: a - b, "*": lambda: a * b,
         "/": lambda: a / b, "^": lambda: a ** b}[op]()
    if isinstance(r, complex) or not math.isfinite(r):
        raise ValueError("Result is not a real, finite number")
    return r

def reduce_once(t):
    """Do one operation on a bracket-free list, following BODMAS."""
    for i in range(len(t) - 1, -1, -1):          # Orders, right to left
        if t[i] == "^":
            if t[i+1] == "neg":
                t[i+1:i+3] = [-t[i+2]]
            t[i-1:i+2] = [apply(t[i-1], "^", t[i+1])]
            return "Order"
    for i in range(len(t) - 1, -1, -1):          # negative signs
        if t[i] == "neg":
            t[i:i+2] = [-t[i+1]]
            return "Sign"
    for op, name in (("/", "Division"), ("*", "Multiplication"),
                     ("+", "Addition"), ("-", "Subtraction")):
        for i, v in enumerate(t):
            # never add first if the left number is being subtracted
            if v == op and not (op == "+" and i >= 2 and t[i-2] == "-"):
                t[i-1:i+2] = [apply(t[i-1], v, t[i+1])]
                return name
    raise ValueError("Invalid expression")

def evaluate(expression):
    t = tokenize(expression)
    steps = [show(t)]
    last = steps[0]
    while len(t) > 1 or (t and t[0] == "("):
        name = "Remove bracket"
        if "(" in t or ")" in t:
            if ")" not in t:
                raise ValueError("A closing bracket is missing")
            end = t.index(")")
            opens = [i for i in range(end) if t[i] == "("]
            if not opens:
                raise ValueError("An opening bracket is missing")
            start = opens[-1]
            part = t[start+1:end]
            if len(part) == 1 and isinstance(part[0], float):
                t[start:end+1] = part
            else:
                name = "Bracket, " + reduce_once(part).lower()
                t[start+1:end] = part
        else:
            name = reduce_once(t)
        if show(t) != last:
            last = show(t)
            steps.append(f"{name}: {last}")
    if not t or not isinstance(t[0], float):
        raise ValueError("Invalid expression")
    return fmt(t[0]), steps

class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/":
            self.send(200, (BASE / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/history":
            rows = db("SELECT expression, result FROM history ORDER BY id DESC LIMIT 10")
            self.send(200, [{"expression": e, "result": r} for e, r in rows])
        else:
            self.send(404, {"error": "Not found"})

    def do_POST(self):
        if self.path != "/calculate":
            return self.send(404, {"error": "Not found"})
        expr = ""
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 2000:
                raise ValueError("Expression is empty or too long")
            expr = str(json.loads(self.rfile.read(size))["expression"])[:200]
            result, steps = evaluate(expr)
            status, reply, code = "OK", {"result": result, "steps": steps}, 200
        except (ValueError, KeyError, TypeError, IndexError, OverflowError, ZeroDivisionError) as e:
            msg = str(e) if type(e) is ValueError else "Invalid expression"
            result, status, reply, code = msg, "ERROR", {"error": msg}, 400
        db("INSERT INTO history(expression,result,status) VALUES(?,?,?)", (expr, result, status))
        self.send(code, reply)

if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT",5000))
    print("Server running at http://localhost:5000")
    ThreadingHTTPServer(("0.0.0.0",port),Handler).serve_forever()
