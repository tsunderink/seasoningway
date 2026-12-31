// 用法：node check.js 頁面.html [頁面選擇器=.pg] [裝置寬pt=375] [一頁寬px=選到的頁寬]
const {chromium}=require('playwright'),path=require('path');
const [,,file,sel='.pg',dev='375',pw]=process.argv;
(async()=>{
const b=await chromium.launch(process.env.SEASONINGWAY_BROWSER?{executablePath:process.env.SEASONINGWAY_BROWSER}:{}),p=await b.newPage({viewport:{width:1600,height:1000}});
await p.goto('file://'+path.resolve(file));await p.evaluate(()=>document.fonts.ready);await p.waitForTimeout(500);
const d=await p.evaluate(()=>[document.documentElement.scrollWidth,document.documentElement.scrollHeight]);
await p.setViewportSize({width:Math.max(1600,d[0]),height:Math.max(1000,d[1])});
await p.addStyleTag({content:'*{pointer-events:auto!important;transition:none!important;animation:none!important}'});
const nPg=await p.locator(sel).count();if(!nPg){console.log('找不到頁面選擇器 '+sel);process.exit(2)}
// 收集每個字的位置與樣式
await p.evaluate(sel=>{
 const pages=[...document.querySelectorAll(sel)],C=[],w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let n,id=0;
 while(n=w.nextNode()){const e=n.parentElement;if(!n.data.trim()||/^(SCRIPT|STYLE|TITLE)$/.test(e.tagName))continue;
  const s=getComputedStyle(e);if(s.visibility=='hidden'||+s.opacity===0)continue;
  const pg=pages.findIndex(q=>q.contains(e));if(pg<0)continue;
  let k=1;const m=e.getScreenCTM&&e.getScreenCTM();if(m)k=Math.hypot(m.a,m.b);
  else for(let q=e;q;q=q.parentElement){const t=getComputedStyle(q).transform;if(t!='none'){const M=new DOMMatrix(t);k*=Math.hypot(M.c,M.d)}}
  let bl=e;while(bl.parentElement&&/^inline/.test(getComputedStyle(bl).display)&&!e.ownerSVGElement)bl=bl.parentElement;
  const fs=parseFloat(s.fontSize)*k,v=s.writingMode.startsWith('vertical');id++;let i=0;
  for(const ch of n.data){const r=document.createRange();r.setStart(n,i);r.setEnd(n,i+=ch.length);if(!ch.trim())continue;
   const q=r.getBoundingClientRect();if(!q.width||!q.height)continue;
   const cx=(q.left+q.right)/2,cy=(q.top+q.bottom)/2,hw=v?fs/2:q.width/2,hh=v?q.height/2:fs/2;
   C.push({ch,id,e,bl,pg,fs,v,wt:s.fontWeight,ls:parseFloat(s.letterSpacing)*k||0,lh:parseFloat(s.lineHeight)*k||0,ta:s.textAlign,col:s.webkitTextFillColor||s.color,sh:s.textShadow!='none'||parseFloat(s.webkitTextStrokeWidth)>1||s.paintOrder.startsWith('stroke'),cx,cy,l:cx-hw,r:cx+hw,t:cy-hh,b:cy+hh})}}
 window.C=C;window.P=pages.map(q=>q.getBoundingClientRect())},sel);
const R=await p.evaluate(()=>{const F=new Map,W=new Map,add=(M,k,c)=>{M.has(k)||M.set(k,new Set);M.get(k).add(c)};const C=window.C,ctx=c=>{const t=c.bl.textContent.replace(/\s+/g,'');return `P${c.pg+1}「${t.slice(0,14)}」`};
 // 1 字疊字
 const G=new Map;C.forEach((c,i)=>{for(let x=Math.floor(c.l/40);x<=c.r/40;x++)for(let y=Math.floor(c.t/40);y<=c.b/40;y++){const k=x+','+y;G.has(k)||G.set(k,[]);G.get(k).push(i)}});
 for(const g of G.values())for(let i=0;i<g.length;i++)for(let j=i+1;j<g.length;j++){const a=C[g[i]],z=C[g[j]];if(/^(z|zl|zr)$/.test(a.e.className)||/^(z|zl|zr)$/.test(z.e.className))continue;if(a.id==z.id&&Math.abs(g[i]-g[j])<2)continue;const m=Math.min(a.fs,z.fs);
  if(Math.min(a.r,z.r)-Math.max(a.l,z.l)>m*.18&&Math.min(a.b,z.b)-Math.max(a.t,z.t)>m*.18)add(F,'字疊字 '+ctx(a)+' × '+ctx(z),a.ch+z.ch)}
 document.querySelectorAll('.col').forEach(e=>{if(e.scrollHeight>e.clientHeight+1)add(F,'欄的內容超出高度 '+(e.scrollHeight-e.clientHeight)+' px P'+(P.findIndex(q=>{const r=e.getBoundingClientRect();return r.left>=q.left-1&&r.left<q.right&&r.top>=q.top-1&&r.top<q.bottom})+1)+'「'+e.textContent.replace(/\s+/g,'').slice(0,14)+'」','')});
 // 2 被蓋住、超出頁面、被裁切
 for(const c of C){const g=P[c.pg];if(c.l<g.left-1||c.r>g.right+1||c.t<g.top-1||c.b>g.bottom+1)add(F,'超出頁面 '+ctx(c),c.ch);
  cover:for(const [ux,uy] of [[0,0],[-.36,-.36],[.36,-.36],[-.36,.36],[.36,.36]])for(const h of document.elementsFromPoint(c.cx+ux*(c.r-c.l),c.cy+uy*(c.b-c.t))){if(h==c.e||h.contains(c.e)||c.e.contains(h))break;const s=getComputedStyle(h);
   if(/^(IMG|CANVAS|VIDEO|image)$/.test(h.tagName)||(h.ownerSVGElement&&!/^(text|tspan|textPath|svg|g)$/.test(h.tagName)&&s.fill!='none')||(!h.ownerSVGElement&&(s.backgroundImage!='none'||!/^rgba.*, 0\)$|transparent/.test(s.backgroundColor)))){add(F,'字被蓋住 '+ctx(c)+' 上層 '+h.tagName+'.'+(h.getAttribute('class')||''),c.ch);break cover}}
  for(let q=c.e.parentElement;q&&!q.ownerSVGElement;q=q.parentElement){const s=getComputedStyle(q);if(s.overflow!='visible'&&q!=document.body&&q!=document.documentElement){const r=q.getBoundingClientRect();if(c.r>r.right+2||c.b>r.bottom+2||c.l<r.left-2||c.t<r.top-2){add(F,'字被裁切 '+ctx(c),c.ch);break}}}}
 // 3 每段：行、行長、行距、孤字、撐開、行首標點
 const B=new Map;C.forEach(c=>{if(c.e.ownerSVGElement)return;B.has(c.bl)||B.set(c.bl,[]);B.get(c.bl).push(c)});const cjk=/[\u3400-\u9fff\u3040-\u30ff]/,rows=[];
 for(const a of B.values()){const v=a[0].v,cnt={};a.forEach(c=>cnt[c.fs.toFixed(1)]=(cnt[c.fs.toFixed(1)]||0)+1);const fs=+Object.entries(cnt).sort((x,y)=>y[1]-x[1])[0][0],L=[];
  a.forEach(c=>{const y=v?-c.cx:c.cy,x=v?c.cy:c.cx,l=L.at(-1);if(l&&Math.abs(l.y-y)<fs*.6&&x>l.x){l.c.push(c);l.x=x}else L.push({y,x,c:[c]})});if(L.length<2)continue;
  const n=Math.max(...L.map(l=>v?(l.c.at(-1).b-l.c[0].t):(l.c.at(-1).r-l.c[0].l)))/fs,lh=(L.at(-1).y-L[0].y)/(L.length-1)/fs;rows.push({k:ctx(a[0]),fs,n:+n.toFixed(1),lh:+lh.toFixed(2),lines:L.length});
  const last=L.at(-1).c.filter(c=>!/[，。、！？；：」』）]/.test(c.ch));if(L.length>2&&last.length<=2)add(W,'末行只剩 '+last.length+' 字 '+ctx(a[0]),last.map(c=>c.ch).join(''));
  L.forEach((l,i)=>{if(i&&/[，。、！？；：」』）】》]/.test(l.c[0].ch))add(W,'標點在行首 '+ctx(a[0]),l.c[0].ch);
   const g=[];l.c.forEach((c,j)=>{const m=l.c[j+1];if(m&&cjk.test(c.ch)&&cjk.test(m.ch)&&c.e==m.e)g.push((v?m.cy-c.cy:m.cx-c.cx)-c.fs-c.ls)});if(g.length>2){const q=g.sort((x,y)=>x-y)[g.length>>1]/fs;if(q>.1)add(W,'字距被撐開 '+Math.round(q*100)+'% '+ctx(a[0])+' 第'+(i+1)+'行','')}})}
 const lim=n=>n<=12?[1.3,1.55]:n<=20?[1.4,1.65]:n<=35?[1.5,1.8]:[1.65,2];
 rows.forEach(r=>{const q=lim(r.n);if(r.lh<q[0]-.02||r.lh>q[1]+.02)add(W,`行距 ${r.lh} 倍（每行 ${r.n} 字，建議 ${q[0]}–${q[1]}） `+r.k,'');if(r.n>40)add(W,'一行超過 40 字 '+r.k,String(r.n))});
 // 4 字級、字重
 const S={};C.forEach(c=>{const k=c.fs.toFixed(1);S[k]=(S[k]||0)+1});const Z=Object.entries(S).map(([a,n])=>[+a,n]).sort((a,b)=>a[0]-b[0]);
 // 5 差一點對齊的左緣
 const near=[];P.forEach((g,i)=>{const X={};document.querySelectorAll('*').forEach(e=>{if(e.ownerSVGElement||!C.some(c=>c.pg==i&&c.bl==e)&&e.tagName!='IMG')return;const r=e.getBoundingClientRect();if(r.width<20||r.left<g.left||r.left>g.right||r.top<g.top||r.top>g.bottom)return;const x=(r.left-g.left).toFixed(1);X[x]=(X[x]||0)+1});const k=Object.keys(X).map(Number).sort((a,b)=>a-b);k.forEach((x,j)=>{const q=k[j+1]-x;if(q>.6&&q<4)near.push(`P${i+1} ${x}／${k[j+1]}`)})});
 const o=M=>[...M].map(([k,s])=>k+([...s].join('')?' 〔'+[...s].join('').slice(0,16)+'〕':''));return{F:o(F),W:o(W),Z,near,wts:[...new Set(C.map(c=>c.wt))].sort(),w:P[0].width}});
// 6 對比：把字藏起來截圖，讀每個字底下的像素
await p.addStyleTag({content:'body *{color:transparent!important;-webkit-text-fill-color:transparent!important;-webkit-text-stroke-color:transparent!important;text-shadow:none!important}svg text,svg text *{fill:transparent!important;stroke:transparent!important}'});
const shot=(await p.screenshot({fullPage:true})).toString('base64');
const con=await p.evaluate(async s=>{const im=new Image;im.src='data:image/png;base64,'+s;await im.decode();const v=document.createElement('canvas');v.width=im.width;v.height=im.height;const x=v.getContext('2d',{willReadFrequently:true});x.drawImage(im,0,0);
 const lin=a=>{a/=255;return a<=.03928?a/12.92:((a+.055)/1.055)**2.4},lum=q=>.2126*lin(q[0])+.7152*lin(q[1])+.0722*lin(q[2]),M=new Map;
 for(const c of C){if(c.e.ownerSVGElement)continue;const m=(c.col.match(/[\d.]+/g)||[]).map(Number);if(m.length<3||m[3]===0)continue;const W=Math.max(1,Math.round(c.r-c.l)),H=Math.max(1,Math.round(c.b-c.t));if(c.l<0||c.t<0)continue;const d=x.getImageData(Math.round(c.l),Math.round(c.t),W,H).data,t=lum(m),q=[];
  for(let i=0;i<d.length;i+=4){const l=lum([d[i],d[i+1],d[i+2]]);q.push((Math.max(l,t)+.05)/(Math.min(l,t)+.05))}q.sort((a,b)=>a-b);const r=q[Math.floor(q.length*.1)],need=c.fs>=24||(c.fs>=18.6&&+c.wt>=700)?3:4.5;
  if(r<need){const k=c.bl,o=M.get(k)||{r:99,n:0,sh:c.sh,pg:c.pg,fs:c.fs};o.r=Math.min(o.r,r);o.n++;M.set(k,o)}}
 return[...M].map(([e,o])=>`對比 ${o.r.toFixed(1)} P${o.pg+1}「${e.textContent.replace(/\s+/g,'').slice(0,14)}」${o.n} 字${o.sh?'（有描邊或陰影，請放大看）':''}`)},shot);
// 7 實際用到的字型
const cdp=await p.context().newCDPSession(p);await cdp.send('DOM.enable');await cdp.send('CSS.enable');const {root}=await cdp.send('DOM.getDocument',{depth:0}),{nodeIds}=await cdp.send('DOM.querySelectorAll',{nodeId:root.nodeId,selector:sel}),fonts={};
for(const id of nodeIds){const all=(await cdp.send('DOM.querySelectorAll',{nodeId:id,selector:'*'})).nodeIds;for(const nodeId of all){const f=(await cdp.send('CSS.getPlatformFontsForNode',{nodeId})).fonts;f.forEach(q=>fonts[q.familyName]=(fonts[q.familyName]||0)+q.glyphCount)}}
const k=+dev/(+pw||R.w),Z=R.Z,big=Z.filter(z=>z[1]>=5),close=[];big.forEach((z,i)=>{const n=big[i+1];if(n&&n[0]/z[0]<1.12)close.push(z[0]+'／'+n[0])});
const say=(t,a)=>{console.log(`\n## ${t}：${a.length}`);a.slice(0,60).forEach(q=>console.log('- '+q));if(a.length>60)console.log('- …')};
say('必修（有一項就不能交）',R.F);say('對比不足（描邊外都必修；地圖標籤、徽章等 SVG 文字沒有檢查，要自己看）',con);say('要逐項看',R.W);say('差一點對齊的左緣（px）',R.near);
console.log(`\n## 統計\n- 字級 ${Z.length} 種：${Z.map(z=>z[0]+'×'+z[1]).join('、')}\n- 差不到 12% 的相鄰字級：${close.join('、')||'無'}\n- 字重：${R.wts.join('、')}\n- 實際字型（含意外的替代字型）：${Object.entries(fonts).sort((a,b)=>b[1]-a[1]).map(a=>a.join('×')).join('、')}\n- 在寬 ${dev}pt 的裝置上整頁顯示時，最小字 ${(Z[0][0]*k).toFixed(1)}pt，最多的字 ${([...Z].sort((a,b)=>b[1]-a[1])[0][0]*k).toFixed(1)}pt`);
await b.close();process.exit(R.F.length||con.some(c=>!c.includes('描邊'))?1:0)})();
