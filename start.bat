@echo off
chcp 65001 >nul
cd /d "%~dp0"
start "" http://localhost:8765/
where node >nul 2>nul
if %errorlevel%==0 (
  node -e "const http=require('http'),fs=require('fs'),path=require('path'),m={'.html':'text/html;charset=utf-8','.js':'application/javascript','.css':'text/css','.webp':'image/webp','.png':'image/png','.svg':'image/svg+xml','.json':'application/json'};http.createServer((q,s)=>{const u=decodeURIComponent((q.url||'/').split('?')[0]);const f=path.join(process.cwd(),u==='/'?'index.html':u);fs.readFile(f,(e,d)=>{if(e){s.writeHead(404);s.end('Not Found');return}s.writeHead(200,{'Content-Type':m[path.extname(f).toLowerCase()]||'application/octet-stream'});s.end(d)})}).listen(8765,'127.0.0.1',()=>console.log('Live2D server running at http://localhost:8765/'))"
) else (
  python -m http.server 8765
)
