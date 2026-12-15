import os, json, sqlite3, secrets, hashlib, hmac, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse
DB=os.environ.get("DATABASE_PATH","/data/forever_casual.sqlite3")
PORT=int(os.environ.get("PORT","8080"))
COOKIE="fc_session"
sessions={}
def connect():
 os.makedirs(os.path.dirname(DB) or ".",exist_ok=True)
 c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; c.execute("PRAGMA foreign_keys=ON"); return c
def hashpw(p,s=None):
 s=s or secrets.token_hex(16)
 return s,hashlib.pbkdf2_hmac("sha256",p.encode(),bytes.fromhex(s),240000).hex()
def init():
 c=connect(); c.executescript("""
 CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE,salt TEXT,hash TEXT,role TEXT DEFAULT 'member');
 CREATE TABLE IF NOT EXISTS characters(id INTEGER PRIMARY KEY,name TEXT UNIQUE,class_role TEXT DEFAULT '',ep REAL DEFAULT 100,gp REAL DEFAULT 100);
 CREATE TABLE IF NOT EXISTS raids(id INTEGER PRIMARY KEY,name TEXT,date TEXT DEFAULT CURRENT_TIMESTAMP);
 CREATE TABLE IF NOT EXISTS loot(id INTEGER PRIMARY KEY,item TEXT,character_id INTEGER,gp REAL,note TEXT DEFAULT '',date TEXT DEFAULT CURRENT_TIMESTAMP);
 CREATE TABLE IF NOT EXISTS wishes(id INTEGER PRIMARY KEY,character_id INTEGER,item TEXT,priority INTEGER DEFAULT 1,note TEXT DEFAULT '');
 CREATE TABLE IF NOT EXISTS transactions(id INTEGER PRIMARY KEY,character_id INTEGER,kind TEXT,amount REAL,reason TEXT,date TEXT DEFAULT CURRENT_TIMESTAMP);
 """); c.commit(); c.close()
class H(BaseHTTPRequestHandler):
 def log_message(self,*a): pass
 def sendj(self,o,code=200):
  b=json.dumps(o).encode(); self.send_response(code); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(b))); self.send_header("Cache-Control","no-store"); self.end_headers(); self.wfile.write(b)
 def body(self):
  n=int(self.headers.get("Content-Length",0))
  if n>100000: raise ValueError("Request too large")
  return json.loads(self.rfile.read(n) or b"{}")
 def who(self):
  token=next((x.split("=",1)[1].strip() for x in self.headers.get("Cookie","").split(";") if x.strip().startswith(COOKIE+"=")),None)
  return sessions.get(token)
 def do_GET(self):
  p=urlparse(self.path).path
  if p=="/":
   b=open("static/index.html","rb").read(); self.send_response(200); self.send_header("Content-Type","text/html; charset=utf-8"); self.send_header("Content-Length",str(len(b))); self.end_headers(); self.wfile.write(b); return
  if p=="/healthz": return self.sendj({"ok":True})
  c=connect()
  if p=="/api/setup":
   n=c.execute("SELECT COUNT(*) FROM users").fetchone()[0]; c.close(); return self.sendj({"needs_admin":n==0})
  u=self.who()
  if not u: c.close(); return self.sendj({"error":"Sign in required"},401)
  if p=="/api/dashboard":
   chars=[dict(x) for x in c.execute("SELECT * FROM characters ORDER BY ep*1.0/gp DESC")]
   for x in chars:x["priority"]=round(x["ep"]/max(x["gp"],100),3)
   loot=[dict(x) for x in c.execute("SELECT loot.*,characters.name character FROM loot JOIN characters ON characters.id=loot.character_id ORDER BY loot.id DESC LIMIT 25")]
   wishes=[dict(x) for x in c.execute("SELECT wishes.*,characters.name character FROM wishes JOIN characters ON characters.id=wishes.character_id ORDER BY priority DESC")]
   raids=[dict(x) for x in c.execute("SELECT * FROM raids ORDER BY id DESC LIMIT 20")]
   c.close(); return self.sendj({"user":u,"members":chars,"loot":loot,"wishlists":wishes,"raids":raids})
  c.close(); return self.sendj({"error":"Not found"},404)
 def do_POST(self):
  p=urlparse(self.path).path
  try:d=self.body()
  except Exception as e:return self.sendj({"error":str(e)},400)
  c=connect()
  try:
   if p=="/api/setup":
    if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]:return self.sendj({"error":"Setup already complete"},409)
    name=str(d.get("username","admin")).strip()[:40]; pw=str(d.get("password",""))
    if len(pw)<12:return self.sendj({"error":"Password must be at least 12 characters"},400)
    s,h=hashpw(pw); c.execute("INSERT INTO users(username,salt,hash,role) VALUES(?,?,?,'admin')",(name,s,h)); c.commit()
    return self.login(name,pw)
   if p=="/api/login":return self.login(str(d.get("username","")),str(d.get("password","")))
   if p=="/api/logout":
    token=next((x.split("=",1)[1].strip() for x in self.headers.get("Cookie","").split(";") if x.strip().startswith(COOKIE+"=")),None); sessions.pop(token,None)
    self.send_response(200); self.send_header("Set-Cookie",COOKIE+"=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"); self.end_headers(); return
   u=self.who()
   if not u:return self.sendj({"error":"Sign in required"},401)
   officer=u["role"] in ("admin","officer")
   if p=="/api/characters":
    name=str(d.get("name","")).strip()
    if not name:return self.sendj({"error":"Character name required"},400)
    c.execute("INSERT INTO characters(name,class_role) VALUES(?,?)",(name,str(d.get("class_role","")))); c.commit(); return self.sendj({"ok":True})
   if p in ("/api/loot","/api/raids") and not officer:return self.sendj({"error":"Officer permission required"},403)
   if p=="/api/loot":
    item=str(d.get("item","")).strip(); cid=int(d.get("character_id",0)); gp=max(0,float(d.get("gp",0)))
    if not item:return self.sendj({"error":"Item required"},400)
    c.execute("INSERT INTO loot(item,character_id,gp,note) VALUES(?,?,?,?)",(item,cid,gp,str(d.get("note","")))); c.execute("UPDATE characters SET gp=gp+? WHERE id=?",(gp,cid)); c.execute("INSERT INTO transactions(character_id,kind,amount,reason) VALUES(?,'GP',?,?)",(cid,gp,"Loot: "+item)); c.commit(); return self.sendj({"ok":True})
   if p=="/api/raids":
    name=str(d.get("name","")).strip(); c.execute("INSERT INTO raids(name) VALUES(?)",(name,)); c.commit(); return self.sendj({"ok":True})
   if p=="/api/wishlist":
    c.execute("INSERT INTO wishes(character_id,item,priority,note) VALUES(?,?,?,?)",(int(d["character_id"]),str(d["item"]),max(1,min(5,int(d.get("priority",1)))),str(d.get("note","")))); c.commit(); return self.sendj({"ok":True})
   return self.sendj({"error":"Not found"},404)
  except sqlite3.IntegrityError:return self.sendj({"error":"That name already exists"},409)
  except Exception as e:return self.sendj({"error":str(e)},400)
  finally:c.close()
 def login(self,name,pw):
  c=connect(); r=c.execute("SELECT * FROM users WHERE username=?",(name,)).fetchone(); c.close()
  if not r or not hmac.compare_digest(hashpw(pw,r["salt"])[1],r["hash"]):return self.sendj({"error":"Invalid username or password"},401)
  token=secrets.token_urlsafe(32); sessions[token]={"username":r["username"],"role":r["role"]}
  self.send_response(200); self.send_header("Content-Type","application/json"); self.send_header("Set-Cookie",f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800"); self.end_headers(); self.wfile.write(json.dumps({"user":sessions[token]}).encode())
if __name__=="__main__":
 init(); ThreadingHTTPServer(("0.0.0.0",PORT),H).serve_forever()
