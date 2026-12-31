import http from "node:http";import fs from "node:fs";import path from "node:path";
const root=process.argv[2],T={".html":"text/html",".js":"text/javascript",".css":"text/css",".json":"application/json",".woff2":"font/woff2"};
http.createServer((q,r)=>{let u=decodeURIComponent(q.url.split("?")[0]);if(!u.startsWith("/cataneval/")){r.writeHead(302,{Location:"/cataneval/"});return r.end()}
let f=path.join(root,path.normalize(u.slice(10)));if(u.endsWith("/"))f=path.join(f,"index.html");if(!f.startsWith(path.resolve(root))||!fs.existsSync(f)){r.writeHead(404);return r.end()}
r.writeHead(200,{"Content-Type":T[path.extname(f)]??"application/octet-stream"});fs.createReadStream(f).pipe(r)}).listen(5200,"127.0.0.1");
