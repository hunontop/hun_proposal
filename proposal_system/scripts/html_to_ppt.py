# -*- coding: utf-8 -*-
from __future__ import annotations

import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

EMU_IN = 914400


PSEUDO_JS = r"""() => {
 const L=[];
 for(const e of document.querySelectorAll('body *')){ if(e.closest('svg')) continue;
  for(const p of ['::before','::after']){ const c=getComputedStyle(e,p); if(!c.content||c.content==='none'||c.content==='normal'||c.display==='none') continue;
   let txt=''; const rest=c.content.replace(/"((?:[^"\\]|\\.)*)"|counter\(([\w-]+)(?:,\s*([\w-]+))?\)/g,(z,q,k,f)=>{ if(k===undefined){txt+=q.replace(/\\(.)/g,'$1');return '';}
     const sib=[...e.parentElement.children].filter(a=>getComputedStyle(a).counterIncrement===getComputedStyle(e).counterIncrement&&getComputedStyle(a,p).content===c.content), i=sib.indexOf(e)+1; txt+=f==='decimal-leading-zero'?String(i).padStart(2,'0'):i; return ''; }).trim();
   if(rest){e.setAttribute('data-rp','1');continue;}
   let css=''; for(const k of c){ if(k!=='content') css+=k+':'+c.getPropertyValue(k)+';'; }
   L.push([e,p,css,txt]); } }
 const st=document.createElement('style'); st.textContent='[data-pb]::before{content:none!important}[data-pa]::after{content:none!important}'; document.head.append(st);
 for(const [e,p,css,t] of L){ const n=document.createElement('x-ps'); n.style.cssText=css; n.textContent=t; const b=p==='::before';
  e.setAttribute(b?'data-pb':'data-pa','1'); b?e.prepend(n):e.append(n); }
 return L.length; }"""

WALK_JS = r"""([rootSel,atRoot]) => {
 const root=document.querySelector(rootSel)||document.body, out=[], notes=[], num=parseFloat; let rid=0;
 const alpha=s=>{const m=(s||'').match(/[\d.]+/g)||[]; return m.length>3?+m[3]:(s==='transparent'?0:1);};
 const mark=(e,mode)=>{const id=String(++rid); e.setAttribute('data-rid',id); return {k:'img',rid:id,mode};};
 const GT='그러데이션 글자는 한 가지 색으로 바뀜', O=atRoot?(r=>({x:r.x,y:r.y}))(root.getBoundingClientRect()):{x:0,y:0};
 const box=r=>({x:r.x-O.x,y:r.y-O.y,w:r.width,h:r.height});
 const zoom=e=>e.offsetWidth?e.getBoundingClientRect().width/e.offsetWidth:1;   // 줄여 보이는 장 — 스타일의 px에 곱한다
 const rad=(v,w,h,z=1)=>{const a=v.split(' '),f=(s,n)=>s.endsWith('%')?num(s)/100*n:(num(s)||0)*z; return [f(a[0],w),f(a[1]||a[0],h)];};
 function key(r){return [r.font,r.wt,r.size,r.color,r.it,r.ul,r.ls].join('|');}
 function emitText(nodes,host,hc,op,clip){
  const lines=[]; let cur=null;
  for(const t of nodes){ const pe=t.parentElement,c=getComputedStyle(pe); if(c.visibility==='hidden') continue;
   const sc=pe.offsetWidth?pe.getBoundingClientRect().width/pe.offsetWidth:1, s=t.data; const g=document.createRange();
   const st={font:c.fontFamily,wt:+c.fontWeight||400,size:num(c.fontSize)*sc,color:c.webkitTextFillColor&&alpha(c.webkitTextFillColor)?c.webkitTextFillColor:c.color,it:c.fontStyle!=='normal',ul:c.textDecorationLine.includes('underline'),ls:(num(c.letterSpacing)||0)*sc};
   if(c.webkitBackgroundClip==='text'){const m=c.backgroundImage.match(/rgba?\([^)]*\)/); if(m) st.color=m[0]; if(!notes.includes(GT)) notes.push(GT);}
   for(let i=0;i<s.length;){ const n=s.codePointAt(i)>0xffff?2:1; g.setStart(t,i); g.setEnd(t,i+n); const r=g.getClientRects()[0]; let ch=s.substr(i,n); i+=n;
    if(!r||(!r.width&&/\s/.test(ch))) continue; if(/\s/.test(ch)&&ch!=='\u00a0') ch=' ';
    if(c.textTransform==='uppercase') ch=ch.toUpperCase(); else if(c.textTransform==='lowercase') ch=ch.toLowerCase();
    const mid=r.y+r.height/2;
    if(!cur||(r.left<cur.r-2&&mid>cur.mid+Math.min(r.height,cur.h)*.45)){cur={l:r.left,r:r.right,t:r.top,b:r.bottom,mid,h:r.height,runs:[]};lines.push(cur);}
    {const p=cur.runs[cur.runs.length-1],gap=r.left-cur.r; if(p&&p.t&&gap>1.5){ const q=p.t.slice(-1); p.t=p.t.slice(0,-1); if(!p.t) cur.runs.pop(); cur.runs.push({...p,t:q,ls:p.ls+gap,k:'gap'}); } }
    cur.l=Math.min(cur.l,r.left);cur.r=Math.max(cur.r,r.right);cur.t=Math.min(cur.t,r.top);cur.b=Math.max(cur.b,r.bottom);
    const last=cur.runs[cur.runs.length-1]; if(last&&last.k===key(st)) last.t+=ch; else cur.runs.push({...st,k:key(st),t:ch}); } }
  const L=lines.filter(l=>l.runs.some(r=>r.t.trim())); if(!L.length) return;
  for(const l of L){ l.runs[0].t=l.runs[0].t.replace(/^ +/,''); const z=l.runs[l.runs.length-1]; z.t=z.t.replace(/ +$/,''); l.runs=l.runs.filter(r=>r.t); }
  const x=Math.min(...L.map(l=>l.l)),r=Math.max(...L.map(l=>l.r)),y=L[0].t,b=L[L.length-1].b, hr=host.getBoundingClientRect();
  let al={center:'center',right:'right',end:'right','-webkit-center':'center'}[hc.textAlign]||'left';
  if(al==='left'&&/flex|grid/.test(hc.display)&&(hc.flexDirection.startsWith('column')?hc.alignItems:hc.justifyContent).includes('center')) al='center';
  if(al==='left'&&L.length===1){ const a=x-hr.left,z=hr.right-r; if(Math.abs(a-z)<1.5&&a>12&&hr.width<1200) al='center'; }
  const lh=L.length>1?(L[L.length-1].mid-L[0].mid)/(L.length-1):Math.max(L[0].b-L[0].t,num(hc.lineHeight)||0);
  if(clip&&(r<clip.l+1||x>clip.r-1||b<clip.t+1||y>clip.b-1)) return;
  out.push({k:'text',x:x-O.x,y:y-O.y,w:r-x,h:b-y,lh,al,op,lines:L.map(l=>l.runs.map(({k,...q})=>q))}); }
 function boxOf(e,c,op,clip){
  const r=e.getBoundingClientRect(); if(!r.width||!r.height) return;
  const Z=zoom(e); let x0=r.left,y0=r.top,x1=r.right,y1=r.bottom, cs=['TopLeft','TopRight','BottomRight','BottomLeft'].map(k=>rad(c['border'+k+'Radius'],r.width,r.height,Z));
  const f=Math.min(1,r.width/(cs[0][0]+cs[1][0]||1),r.width/(cs[3][0]+cs[2][0]||1),r.height/(cs[0][1]+cs[3][1]||1),r.height/(cs[1][1]+cs[2][1]||1)); cs=cs.map(a=>[a[0]*f,a[1]*f]);
  if(clip){ x0=Math.max(x0,clip.l);y0=Math.max(y0,clip.t);x1=Math.min(x1,clip.r);y1=Math.min(y1,clip.b); if(x1-x0<.3||y1-y0<.3) return;
   for(const q of clip.round){ const P=[[q.l,q.t],[q.r,q.t],[q.r,q.b],[q.l,q.b]],B=[[x0,y0],[x1,y0],[x1,y1],[x0,y1]];
    for(let i=0;i<4;i++) if(Math.abs(P[i][0]-B[i][0])<1.6&&Math.abs(P[i][1]-B[i][1])<1.6) cs[i]=[Math.max(cs[i][0],q.cs[i][0]),Math.max(cs[i][1],q.cs[i][1])]; } }
  const S=['Top','Right','Bottom','Left'].map(k=>({w:(num(c['border'+k+'Width'])||0)*Z,c:c['border'+k+'Color'],s:c['border'+k+'Style']})).map(b=>b.s==='none'||b.s==='hidden'||!alpha(b.c)?{...b,w:0}:b);
  const same=S.every(b=>b.w===S[0].w&&b.c===S[0].c&&b.s===S[0].s), g=c.backgroundImage!=='none'?c.backgroundImage:'', b={x:x0-O.x,y:y0-O.y,w:x1-x0,h:y1-y0};
  const sh=c.boxShadow!=='none'?c.boxShadow:'';
  let pts=null; const cp=c.clipPath;
  if(cp&&cp.startsWith('polygon(')){ pts=cp.slice(8,-1).split(',').map(p=>p.trim().split(/\s+/).slice(-2).map((v,i)=>(v.endsWith('%')?num(v)/100*(i?r.height:r.width):num(v)*Z)+(i?r.top-O.y:r.left-O.x))); }
  const id=b=>b.w+b.c+b.s, M=same?S[0]:(S.find(b=>S.filter(q=>id(q)===id(b)).length>2)||{w:0,c:'',s:''});
  if(alpha(c.backgroundColor)||g||M.w||sh) out.push({k:pts?'poly':'box',...b,pts,cs,bg:c.backgroundColor,img:g,sh,z:Z,op,bw:pts?0:M.w,bc:M.c,bs:M.s});
  if(!same&&!pts){ const w=b.w,h=b.h, R=[[b.x,b.y,w,S[0].w],[b.x+w-S[1].w,b.y,S[1].w,h],[b.x,b.y+h-S[2].w,w,S[2].w],[b.x,b.y,S[3].w,h]];
   S.forEach((s,i)=>{ if(!s.w||(M.w&&id(s)===id(M))) return; const [x,y,w2,h2]=R[i]; out.push({k:'box',x,y,w:w2,h:h2,within:cs.some(q=>q[0]>.4)?{...b,cs}:null,cs:[[0,0],[0,0],[0,0],[0,0]],bg:s.c,img:'',sh:'',op,bw:0,bc:'',bs:''}); }); } }
 function svg(e,op){
  const sh=[...e.querySelectorAll('path,rect,circle,ellipse,polygon,polyline,line,use,image,foreignObject')], tx=[...e.querySelectorAll('text')];
  const simple=sh.length&&sh.length<=8&&!e.querySelector('use,image,foreignObject,line,polyline,mask,clipPath,filter')&&sh.every(p=>{const c=getComputedStyle(p);
   return c.stroke==='none'&&/^rgb/.test(c.fill)&&c.opacity==='1'&&!(p.tagName==='path'&&((p.getAttribute('d')||'').match(/[Mm]/g)||[]).length!==1);})&&getComputedStyle(e).filter==='none';
  if(simple) for(const p of sh){ const q=[],m=p.getScreenCTM(),n=p.getTotalLength(),N=Math.min(120,Math.max(24,Math.round(n/2))), c=getComputedStyle(p); let P=[];
    const d=p.getAttribute('d')||''; if(p.tagName==='polygon') P=[...p.points].map(a=>[a.x,a.y]);
    else if(p.tagName==='path'&&/^[MLHVZmlhvz\s\d.,-]+$/.test(d)){ let x=0,y=0; for(const t of d.matchAll(/([MLHVZ])([^MLHVZ]*)/gi)){const a=(t[2].match(/-?(?:\d+\.?\d*|\.\d+)/g)||[]).map(Number),R=t[1]!==t[1].toUpperCase(),C=t[1].toUpperCase();
      if(C==='H'){for(const v of a){x=R?x+v:v;P.push([x,y]);}} else if(C==='V'){for(const v of a){y=R?y+v:v;P.push([x,y]);}} else for(let i=0;i+1<a.length;i+=2){x=R?x+a[i]:a[i];y=R?y+a[i+1]:a[i+1];P.push([x,y]);}} }
    else for(let i=0;i<N;i++){const t=p.getPointAtLength(n*i/N);P.push([t.x,t.y]);}
    for(const [x,y] of P){const t=new DOMPoint(x,y).matrixTransform(m);q.push([t.x-O.x,t.y-O.y]);} if(q.length>2) out.push({k:'poly',pts:q,bg:c.fill,img:'',sh:'',op:op*(+c.fillOpacity||1),bw:0,bc:'',bs:'',...box(p.getBoundingClientRect())}); }
  else if(sh.length) out.push({...mark(e,'svg'),...box(e.getBoundingClientRect())});
  for(const t of tx){ const leaf=[...t.querySelectorAll('tspan')].filter(s=>!s.querySelector('tspan')); for(const s of (leaf.length?leaf:[t])){ const r=s.getBoundingClientRect?s.getBoundingClientRect():t.getBoundingClientRect(),c=getComputedStyle(s),v=s.textContent.trim().replace(/\s+/g,' '); if(!v||!r.width) continue;
    const z=Math.abs(t.getScreenCTM().a)||1; out.push({k:'text',...box(r),lh:r.height,op,al:{middle:'center',end:'right'}[c.textAnchor]||'left',lines:[[{t:v,font:c.fontFamily,wt:+c.fontWeight||400,size:num(c.fontSize)*z,color:c.fill,it:c.fontStyle!=='normal',ul:false,ls:0}]]}); } } }
 function walk(e,op,clip){
  const c=getComputedStyle(e); if(c.display==='none'||/^(STYLE|SCRIPT|TEMPLATE|NOSCRIPT|BR)$/.test(e.tagName)) return;
  op*=+c.opacity; if(op<.02) return; const r=e.getBoundingClientRect(), vis=c.visibility!=='hidden';
  if(e.tagName.toLowerCase()==='svg'){ if(vis&&r.width) svg(e,op); return; }
  if(/^(IMG|CANVAS|VIDEO|PICTURE|IFRAME|OBJECT)$/.test(e.tagName)){ if(vis&&r.width&&r.height){ const f=e.getAttribute('data-file'); out.push(f?{k:'img',file:f,...box(r)}:{...mark(e,'tree'),...box(r)}); } return; }
  const M=c.transform.match(/matrix(3d)?\(([^)]*)\)/), m=M&&M[2].split(',').map(Number);
  if((m&&(M[1]||Math.abs(m[1])>.001||Math.abs(m[2])>.001||m[0]<0))||(c.writingMode&&c.writingMode!=='horizontal-tb')){ if(r.width&&vis){ if(e.textContent.trim()) notes.push('돌린 글은 그림으로 남음: '+e.textContent.trim().replace(/\s+/g,' ').slice(0,20)); out.push({...mark(e,'tree'),...box(r)}); } return; }
  const g=c.backgroundImage, multi=(g.match(/gradient\(|url\(/g)||[]).length>1, hard=(g!=='none'&&(multi||!g.startsWith('linear-gradient('))&&c.webkitBackgroundClip!=='text')||c.filter!=='none'||(c.maskImage&&c.maskImage!=='none')||(c.clipPath!=='none'&&!c.clipPath.startsWith('polygon('))||c.mixBlendMode!=='normal'||/inset/.test(c.boxShadow)||(c.borderImageSource&&c.borderImageSource!=='none')||e.hasAttribute('data-rp')||(!e.clientWidth&&!e.clientHeight&&num(c.borderTopWidth)+num(c.borderBottomWidth)>3&&r.width>3);
  if(vis&&e!==document.body){ if(hard){ if(r.width&&r.height) out.push({...mark(e,'own'),...box(r)}); } else if(c.webkitBackgroundClip!=='text'){ if(c.display==='inline'){ if(e.getClientRects().length===1) boxOf(e,c,op,clip); } else boxOf(e,c,op,clip); } }
  let cl=clip; if(/hidden|clip/.test(c.overflowX+c.overflowY)&&r.width){ const Z=zoom(e), B=['Left','Top','Right','Bottom'].map(k=>(num(c['border'+k+'Width'])||0)*Z), q={l:r.left+B[0],t:r.top+B[1],r:r.right-B[2],b:r.bottom-B[3]};
   const cs=['TopLeft','TopRight','BottomRight','BottomLeft'].map((k,i)=>{const a=rad(c['border'+k+'Radius'],r.width,r.height,Z),f=Math.min(1,r.width/(2*a[0]||1),r.height/(2*a[1]||1)),b=B[i===0||i===3?0:2]; return [Math.max(0,a[0]*f-b),Math.max(0,a[1]*f-b)];});
   cl={l:clip?Math.max(clip.l,q.l):q.l,t:clip?Math.max(clip.t,q.t):q.t,r:clip?Math.min(clip.r,q.r):q.r,b:clip?Math.min(clip.b,q.b):q.b,round:[...(clip?clip.round:[]),{...q,cs}]}; }
  if(c.display==='list-item'&&c.listStyleType!=='none'&&vis){ const w=document.createTreeWalker(e,4); let t; while((t=w.nextNode())&&!t.data.trim()); if(t){ const R=document.createRange(); R.selectNodeContents(t); const q=[...R.getClientRects()].find(a=>a.width); if(q){
    const s=num(c.fontSize)*zoom(e),i=[...e.parentElement.children].filter(a=>a.tagName==='LI').indexOf(e)+1,v=c.listStyleType==='decimal'?i+'.':'•',w2=v.length*s*.5; out.push({k:'text',x:q.left-O.x-s*.45-w2,y:q.top-O.y,w:w2,h:q.height,lh:q.height,al:'left',op,mk:1,lines:[[{t:v,font:c.fontFamily,wt:+c.fontWeight||400,size:s,color:c.color,it:false,ul:false,ls:0}]]}); } } }
  let seg=[]; const flush=()=>{ if(seg.length){emitText(seg,e,c,op,cl);seg=[];} }, later=[];
  const inl=n=>{ for(const t of n.childNodes){ if(t.nodeType===3){ if(t.data) seg.push(t);} else if(t.nodeType===1&&t.tagName!=='BR'){ const d=getComputedStyle(t); if(d.display==='none') continue; if(d.display==='inline'&&!/^(IMG|svg|CANVAS)$/.test(t.tagName)&&d.position!=='absolute'){ boxInline(t,d); inl(t);} else {flush();walk(t,op,cl);} } } };
  const boxInline=(t,d)=>{ if(t.getClientRects().length===1&&getComputedStyle(t).visibility!=='hidden') boxOf(t,d,op,cl); };
  for(const n of e.childNodes){ if(n.nodeType===3){ if(n.data.trim()||seg.length) seg.push(n); continue; } if(n.nodeType!==1||n.tagName==='BR') continue; const d=getComputedStyle(n);
   if(d.display==='inline'&&!/^(IMG|svg|CANVAS|VIDEO)$/.test(n.tagName)&&d.position==='static'&&d.opacity==='1'){ boxInline(n,d); inl(n); continue; }
   if(d.position==='absolute'||d.position==='fixed'){ const z=parseInt(d.zIndex); (z<0?(q=>{flush();walk(q,op,cl)}):(q=>later.push([z||0,later.length,q])))(n); if(!(z<0)&&n.previousSibling&&n.previousSibling.nodeType===3) flush(); continue; }
   if(parseInt(d.zIndex)>0){ later.push([parseInt(d.zIndex),later.length,n]); continue; }
   flush(); walk(n,op,cl); }
  flush(); later.sort((a,b)=>a[0]-b[0]||a[1]-b[1]).forEach(q=>walk(q[2],op,cl)); }
 const bc=getComputedStyle(document.body).backgroundColor,hc=getComputedStyle(document.documentElement).backgroundColor;
 walk(root,1,null);
 return {items:out,notes,bg:alpha(bc)?bc:alpha(hc)?hc:'rgb(255, 255, 255)'}; }"""

INK_CSS = ("html,body{background:#fff!important}*{background:none!important;border-color:transparent!important;box-shadow:none!important;"
           "text-shadow:none!important;filter:none!important;opacity:1!important;outline-color:transparent!important;color:#000!important;"
           "-webkit-text-fill-color:#000!important;-webkit-mask:none!important}img,canvas,video{visibility:hidden!important}"
           "svg *{fill:none!important;stroke:none!important}svg text,svg tspan{fill:#000!important}")


def have_browser() -> bool:
    try:
        import playwright
    except ImportError:
        return False
    return True


def _raster(page, it: dict, out: Path) -> None:
    rid = it["rid"]
    own = it["mode"] != "tree"
    css = ("html,body{background:transparent!important}*{visibility:hidden!important}"
           f"[data-rid='{rid}']{{visibility:visible!important" + (";color:transparent!important;-webkit-text-fill-color:transparent!important" if own else "") + "}")
    if it["mode"] in ("tree", "svg"):
        css += f"[data-rid='{rid}'] *{{visibility:visible!important}}"
    if it["mode"] == "svg":
        css += f"[data-rid='{rid}'] text{{visibility:hidden!important}}[data-rid='{rid}'] text *{{visibility:hidden!important}}"
    page.evaluate("c => { const s=document.createElement('style'); s.id='x-ras'; s.textContent=c; document.head.append(s); }", css)
    vw = page.viewport_size
    ox, oy = it.pop("_o", (0, 0))
    pad = 24 if own else 2
    x0, y0 = max(0.0, it["x"] + ox - pad), max(0.0, it["y"] + oy - pad)
    x1, y1 = min(vw["width"], it["x"] + ox + it["w"] + pad), min(vw["height"], it["y"] + oy + it["h"] + pad)
    x0, y0, x1, y1 = math.floor(x0), math.floor(y0), math.ceil(x1), math.ceil(y1)
    if x1 - x0 >= 1 and y1 - y0 >= 1:
        page.screenshot(path=str(out), clip={"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0}, omit_background=True)
        from PIL import Image
        with Image.open(out) as im:
            im = im.convert("RGBA")
            bb = im.getchannel("A").getbbox()
            if bb:
                sc = im.width / (x1 - x0)
                im.crop(bb).save(out)
                it.update(x=x0 + bb[0] / sc - ox, y=y0 + bb[1] / sc - oy, w=(bb[2] - bb[0]) / sc, h=(bb[3] - bb[1]) / sc, file=out.name)
    page.evaluate("() => document.getElementById('x-ras').remove()")


def _diff(a: bytes, b: bytes) -> int:
    import io
    from PIL import Image, ImageChops
    x, y = (Image.open(io.BytesIO(v)).convert("RGB") for v in (a, b))
    if x.size != y.size:
        return 1 << 30
    return ImageChops.difference(x, y).convert("L").point(lambda v: 255 if v > 60 else 0).histogram()[255]


def extract(page, open_page, root: str, art_dir: Path, stem: str, at_root: bool = False) -> dict:
    before, lost = page.screenshot(), False
    if page.evaluate(PSEUDO_JS) and _diff(before, page.screenshot()) > 24:
        open_page()
        page.evaluate("""() => { for(const e of document.querySelectorAll('body *')) for(const p of ['::before','::after']){
            const c=getComputedStyle(e,p).content; if(c&&c!=='none'&&c!=='normal') e.setAttribute('data-rp','1'); } }""")
        lost = True
    got = page.evaluate(WALK_JS, [root, at_root])
    off = page.evaluate("s => { const r=document.querySelector(s); if(!r) return [0,0]; const b=r.getBoundingClientRect(); return [b.x,b.y]; }", root) if at_root else [0, 0]
    if lost:
        got["notes"].append("글 앞뒤 장식을 도형으로 옮기지 못해 그림으로 남김")
    n = 0
    for it in got["items"]:
        if it["k"] == "img" and not it.get("file"):
            n += 1
            it["_o"] = tuple(off)
            _raster(page, it, art_dir / f"{stem}_p{n}.png")
    got["items"] = [i for i in got["items"] if i["k"] != "img" or i.get("file")]
    page.add_style_tag(content=INK_CSS)
    page.wait_for_timeout(60)
    page.screenshot(path=str(art_dir / f"{stem}_ink.png"))
    got["off"] = off
    return got


_WT = {100: "Thin", 200: "ExtraLight", 300: "Light", 500: "Medium", 600: "SemiBold", 800: "ExtraBold", 900: "Black"}


def face(stack: str, wt: int) -> "tuple[str, bool]":
    names = [x.strip().strip("\"'") for x in str(stack or "").split(",")]
    fam = next((x for x in names if x and x.lower() not in ("sans-serif", "serif", "system-ui", "monospace", "-apple-system")), "맑은 고딕")
    low = fam.lower().replace(" ", "")
    if low.startswith("gmarket"):
        return "Gmarket Sans TTF " + ("Light" if wt <= 300 else "Medium" if wt < 600 else "Bold"), False
    if low.startswith("pretendard"):
        return ("Pretendard" + (f" {_WT[wt]}" if wt in _WT else ""), wt == 700)
    return fam, wt >= 600


A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def _rgba(s: str, op: float = 1.0) -> "tuple[str, float]":
    v = [float(x) for x in re.findall(r"[\d.]+", s or "")]
    if len(v) < 3:
        return "000000", 0.0
    return "%02X%02X%02X" % tuple(min(255, int(round(x))) for x in v[:3]), (v[3] if len(v) > 3 else 1.0) * op


def _clr(s: str, op: float = 1.0) -> str:
    h, a = _rgba(s, op)
    return f'<a:srgbClr xmlns:a="{A}" val="{h}">' + (f'<a:alpha val="{int(a * 100000)}"/>' if a < 0.999 else "") + "</a:srgbClr>"


def _mix(color: str, op: float, bg: str) -> str:
    if op > .995:
        return color
    a, b = ([float(x) for x in re.findall(r"[\d.]+", v)][:3] for v in (color, bg))
    return "rgb(%d,%d,%d)" % tuple(round(x * op + y * (1 - op)) for x, y in zip(a, b)) if len(a) == len(b) == 3 else color


_SIDE = {"to top": 0, "to right": 90, "to bottom": 180, "to left": 270}


def gradient(css: str, w: float, h: float) -> "tuple[float, list[tuple[float, str]]] | None":
    m = re.match(r"linear-gradient\((.*)\)$", css or "", re.S)
    if not m:
        return None
    body = m[1]
    head = re.match(r"\s*(?:([-\d.]+)deg|(to [a-z ]+?))\s*,", body)
    ang = 180.0
    if head:
        if head[1]:
            ang = float(head[1])
        elif head[2].strip() in _SIDE:
            ang = float(_SIDE[head[2].strip()])
        else:
            dx, dy = (1 if "right" in head[2] else -1), (1 if "bottom" in head[2] else -1)
            ang = math.degrees(math.atan2(dx * h, -dy * w)) % 360
        body = body[head.end():]
    line = abs(w * math.sin(math.radians(ang))) + abs(h * math.cos(math.radians(ang))) or 1.0
    raw = [(c, (float(p) / (100 if u == "%" else line)) if p else None)
           for c, p, u in re.findall(r"(rgba?\([^)]*\)|transparent)(?:\s+([-\d.]+)(%|px))?", body)]
    if len(raw) < 2:
        return None
    pos = [p for _c, p in raw]
    pos[0] = 0.0 if pos[0] is None else pos[0]
    pos[-1] = 1.0 if pos[-1] is None else pos[-1]
    for i in range(1, len(pos) - 1):
        if pos[i] is None:
            j = next(k for k in range(i, len(pos)) if pos[k] is not None)
            pos[i] = pos[i - 1] + (pos[j] - pos[i - 1]) / (j - i + 1)
    return ang, [(min(1.0, max(0.0, p)), c if c != "transparent" else "rgba(255,255,255,0)") for (c, _), p in zip(raw, pos)]


def _paint(sp, o: dict, U: float) -> None:
    from lxml import etree
    from pptx.oxml.ns import qn
    pr = sp._element.spPr
    for t in ("solidFill", "gradFill", "noFill", "ln", "effectLst"):
        for x in pr.findall(qn("a:" + t)):
            pr.remove(x)
    op, g = o.get("op", 1.0), gradient(o.get("img") or "", o["w"], o["h"])
    if g:
        gs = "".join(f'<a:gs pos="{int(p * 100000)}">{_clr(c, op)}</a:gs>' for p, c in g[1])
        x = f'<a:gradFill xmlns:a="{A}" rotWithShape="1"><a:gsLst>{gs}</a:gsLst><a:lin ang="{int((g[0] - 90) % 360 * 60000)}" scaled="0"/></a:gradFill>'
    elif _rgba(o["bg"])[1] <= 0:
        x = f'<a:noFill xmlns:a="{A}"/>'
    else:
        x = f'<a:solidFill xmlns:a="{A}">{_clr(o["bg"], op)}</a:solidFill>'
    pr.append(etree.fromstring(x))
    if o.get("bw"):
        dash = {"dashed": '<a:prstDash val="dash"/>', "dotted": '<a:prstDash val="sysDot"/>'}.get(o.get("bs"), "")
        pr.append(etree.fromstring(f'<a:ln xmlns:a="{A}" w="{int(o["bw"] * U)}"><a:solidFill>{_clr(o["bc"], op)}</a:solidFill>{dash}</a:ln>'))
    else:
        pr.append(etree.fromstring(f'<a:ln xmlns:a="{A}"><a:noFill/></a:ln>'))
    s = re.match(r"(rgba?\([^)]*\)) ([\d.-]+)px ([\d.-]+)px ([\d.]+)px", o.get("sh") or "")
    eff = ""
    if s and _rgba(s[1])[1] > 0:
        z = float(o.get("z") or 1)
        dx, dy = float(s[2]) * z, float(s[3]) * z
        eff = (f'<a:outerShdw blurRad="{int(float(s[4]) * z * U)}" dist="{int(math.hypot(dx, dy) * U)}" dir="{int(math.degrees(math.atan2(dy, dx)) % 360 * 60000)}" '
               f'algn="ctr" rotWithShape="0">{_clr(s[1], op)}</a:outerShdw>')
    pr.append(etree.fromstring(f'<a:effectLst xmlns:a="{A}">{eff}</a:effectLst>'))
    st = sp._element.find(qn("p:style"))
    if st is not None:
        sp._element.remove(st)


def _round_pts(x: float, y: float, w: float, h: float, cs: list) -> list:
    pts = []
    for (rx, ry), cx, cy, a0 in ((cs[0], x + cs[0][0], y + cs[0][1], 180), (cs[1], x + w - cs[1][0], y + cs[1][1], 270),
                                 (cs[2], x + w - cs[2][0], y + h - cs[2][1], 0), (cs[3], x + cs[3][0], y + h - cs[3][1], 90)):
        n = 8 if min(rx, ry) > 0.4 else 0
        for i in range(n + 1):
            t = math.radians(a0 + (90 * i / n if n else 0))
            pts.append((cx + rx * math.cos(t), cy + ry * math.sin(t)))
    return pts


def _clip(pts: list, x0: float, y0: float, x1: float, y1: float) -> list:
    for ax, lim, sign in ((0, x0, 1), (0, x1, -1), (1, y0, 1), (1, y1, -1)):
        out = []
        for i, b in enumerate(pts):
            a = pts[i - 1]
            ia, ib = (a[ax] - lim) * sign >= 0, (b[ax] - lim) * sign >= 0
            if ia != ib:
                t = (lim - a[ax]) / (b[ax] - a[ax])
                out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            if ib:
                out.append(b)
        pts = out
    return pts


def place(slide, doc: dict, art_dir: Path, *, ox: float = 0, oy: float = 0, U: float, ink: bool = False) -> dict:
    from lxml import etree
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.util import Emu, Pt
    X, Y, D = (lambda v: Emu(int(round(ox + v * U)))), (lambda v: Emu(int(round(oy + v * U)))), (lambda v: Emu(max(1, int(round(v * U)))))
    cnt = {"text": 0, "shape": 0, "pic": 0}
    pt = U / 12700
    for o in doc["items"]:
        k = o["k"]
        if k != "text" and ink:
            continue
        if k in ("box", "poly"):
            cnt["shape"] += 1
            pts = o.get("pts")
            if o.get("within"):
                b = o["within"]
                pts = _clip(_round_pts(b["x"], b["y"], b["w"], b["h"], b["cs"]), o["x"], o["y"], o["x"] + o["w"], o["y"] + o["h"])
                if len(pts) < 3:
                    continue
            elif k == "box":
                q = o["bw"] / 2
                x, y, w, h = o["x"] + q, o["y"] + q, max(o["w"] - 2 * q, .1), max(o["h"] - 2 * q, .1)
                cs = [(max(0, a - q), max(0, b - q)) for a, b in o["cs"]]
                r = cs[0][0]
                if all(abs(v - r) < .6 for c in cs for v in c):
                    sp = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if r > .4 else MSO_SHAPE.RECTANGLE, X(x), Y(y), D(w), D(h))
                    if r > .4:
                        sp.adjustments[0] = min(.5, r / min(w, h))
                elif all(abs(a - w / 2) < .8 and abs(b - h / 2) < .8 for a, b in cs):
                    sp = slide.shapes.add_shape(MSO_SHAPE.OVAL, X(x), Y(y), D(w), D(h))
                else:
                    pts = _round_pts(x, y, w, h, cs)
            if pts:
                p = [(int(ox + a * U), int(oy + b * U)) for a, b in pts]
                f = slide.shapes.build_freeform(*p[0], scale=1.0)
                f.add_line_segments(p[1:], close=True)
                sp = f.convert_to_shape()
            _paint(sp, o, U)
            sp.name = f"도형 {cnt['shape']}"
        elif k == "img":
            cnt["pic"] += 1
            sp = slide.shapes.add_picture(str(Path(art_dir) / o["file"]), X(o["x"]), Y(o["y"]), D(o["w"]), D(o["h"]))
            sp.name = f"그림 {cnt['pic']}"
        else:
            cnt["text"] += 1
            a = o.get("adj") or {}
            pad = {"left": (0, 24), "center": (24, 24), "right": (24, 0)}[o["al"]]
            sp = slide.shapes.add_textbox(X(o["x"] - pad[0] + a.get("dx", 0)), Y(o["y"] + a.get("dy", 0)), D(o["w"] + sum(pad)), D(o["h"]))
            sp.name = "글 " + "".join(r["t"] for r in o["lines"][0])[:14]
            tf = sp.text_frame
            tf.word_wrap = False
            tf.vertical_anchor = MSO_ANCHOR.TOP
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            pg = tf.paragraphs[0]
            pg.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}[o["al"]]
            pg.line_spacing = Pt(round(max(o["lh"], 1) * pt, 2))
            for i, line in enumerate(o["lines"]):
                if i:
                    pg.add_line_break()
                for run in line:
                    r = pg.add_run()
                    r.text = run["t"]
                    name, bold = face(run["font"], run["wt"])
                    r.font.size = Pt(max(1, round(run["size"] * pt, 1)))
                    r.font.bold, r.font.italic, r.font.underline = bold, bool(run["it"]), bool(run["ul"])
                    r.font.name = name
                    rp = r._r.get_or_add_rPr()
                    rp.insert(0, etree.fromstring(f'<a:solidFill xmlns:a="{A}">{_clr("rgb(0,0,0)" if ink else _mix(run["color"], o.get("op", 1), doc["bg"]))}</a:solidFill>'))
                    rp.set("spc", str(int(round((run["ls"] + a.get("ls", 0)) * pt * 100))))
                    rp.set("lang", "ko-KR")
                    rp.find(qn("a:latin")).addnext(etree.fromstring(f'<a:ea xmlns:a="{A}" typeface="{name}"/>'))
    return cnt


def place_body(slide, doc: dict, art_dir: Path, *, ox: float, oy: float, U: float) -> dict:
    bg = {"k": "box", "x": 0, "y": 0, "w": doc["w"], "h": doc["h"], "cs": [[0, 0]] * 4, "bg": doc["bg"], "img": "", "sh": "", "op": 1, "bw": 0, "bc": "", "bs": ""}
    return place(slide, {**doc, "items": [bg, *doc["items"]]}, art_dir, ox=ox, oy=oy, U=U)


def have_powerpoint() -> bool:
    if sys.platform != "win32" or os.environ.get("AUTOPROPOSAL_NO_POWERPOINT"):
        return False
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, "PowerPoint.Application"))
        return True
    except OSError:
        return False


def export(jobs: "list[tuple[Path, Path, int, int]]", timeout: int = 120) -> "str | None":
    q = lambda p: "'" + str(Path(p).resolve()).replace("'", "''") + "'"
    body = "".join(f"$p=$a.Presentations.Open({q(s)},-1,0,0);try{{$p.Slides(1).Export({q(d)},'PNG',{w},{h})}}finally{{$p.Close()}};" for s, d, w, h in jobs)
    ps = ("$ErrorActionPreference='Stop';$a=New-Object -ComObject PowerPoint.Application;try{" + body
          + "}finally{if($a.Presentations.Count -eq 0){$a.Quit()}}")
    for _s, d, _w, _h in jobs:
        Path(d).unlink(missing_ok=True)
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"PowerPoint로 찍지 못했다: {type(exc).__name__}"
    if r.returncode or not all(Path(d).is_file() for _s, d, _w, _h in jobs):
        return "PowerPoint로 찍지 못했다: " + " ".join((r.stderr or "").split())[:160]
    return None


def write_single(doc: dict, art_dir: Path, w: int, h: int, U: float, out: Path, ink: bool = False) -> dict:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Emu
    P = Presentation()
    P.slide_width, P.slide_height = Emu(int(w * U)), Emu(int(h * U))
    s = P.slides.add_slide(P.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = RGBColor.from_string("FFFFFF" if ink else _rgba(doc["bg"])[0])
    cnt = place(s, doc, art_dir, U=U, ink=ink)
    P.save(str(out))
    return cnt


def _ink_box(im, b) -> "tuple | None":
    x0, y0, x1, y1 = max(0, int(b[0])), max(0, int(b[1])), min(im.width, int(math.ceil(b[2]))), min(im.height, int(math.ceil(b[3])))
    if x1 <= x0 or y1 <= y0:
        return None
    bb = im.crop((x0, y0, x1, y1)).point(lambda v: 255 if v < 140 else 0).getbbox()
    return (bb[0] + x0, bb[1] + y0, bb[2] + x0, bb[3] + y0) if bb else None


def _windows(texts: list, w: int, h: int) -> list:
    out = []
    for i, t in enumerate(texts):
        px, py = 40.0, 14.0
        for j, u in enumerate(texts):
            if i == j:
                continue
            gx = max(u["x"] - (t["x"] + t["w"]), t["x"] - (u["x"] + u["w"]))
            gy = max(u["y"] - (t["y"] + t["h"]), t["y"] - (u["y"] + u["h"]))
            if gy < 14 and gx > 0:
                px = min(px, gx / 2)
            if gx < 40 and gy > 0:
                py = min(py, gy / 2)
        out.append((t["x"] - px, t["y"] - py, t["x"] + t["w"] + px, t["y"] + t["h"] + py))
    return out


def calibrate(slides: "list[dict]", art_dir: Path, U_of, rounds: int = 3) -> "str | None":
    from PIL import Image
    todo = []
    for s in slides:
        T = [i for i in s["doc"]["items"] if i["k"] == "text"]
        if T:
            ink = Image.open(art_dir / f"{s['stem']}_ink.png").convert("L")
            ox, oy = s["doc"].get("off") or (0, 0)
            ink = ink.resize((s["vw"], s["vh"]), Image.LANCZOS).crop((round(ox), round(oy), round(ox) + s["w"], round(oy) + s["h"]))
            win = _windows(T, s["w"], s["h"])
            for t in T:
                t["adj"] = {"dx": 0.0, "dy": 0.0, "ls": 0.0}
            todo.append((s, T, win, [_ink_box(ink, b) for b in win]))
    for _ in range(rounds if todo else 0):
        jobs = []
        for s, *_r in todo:
            f = art_dir / f"{s['stem']}_cal.pptx"
            write_single(s["doc"], art_dir, s["w"], s["h"], U_of(s), f, ink=True)
            jobs.append((f, art_dir / f"{s['stem']}_cal.png", s["w"], s["h"]))
        err = export(jobs)
        if err:
            for _s, T, _w, _g in todo:
                for t in T:
                    t.pop("adj", None)
            return err
        for s, T, win, want in todo:
            im = Image.open(art_dir / f"{s['stem']}_cal.png").convert("L")
            for t, b, q in zip(T, win, want):
                z = _ink_box(im, b)
                if not q or not z:
                    continue
                a, n = t["adj"], max(sum(len(r["t"]) for r in line) for line in t["lines"])
                size = max(r["size"] for r in t["lines"][0])
                a["ls"] = max(-.12 * size, min(.12 * size, a["ls"] + ((q[2] - q[0]) - (z[2] - z[0])) / max(n, 1) * .9))
                dx = {"left": q[0] - z[0], "right": q[2] - z[2], "center": ((q[0] + q[2]) - (z[0] + z[2])) / 2}[t["al"]]
                a["dx"] = max(-30, min(30, a["dx"] + dx))
                a["dy"] = max(-30, min(30, a["dy"] + q[1] - z[1]))
    for s, *_r in todo:
        for x in ("_cal.pptx", "_cal.png"):
            (art_dir / f"{s['stem']}{x}").unlink(missing_ok=True)
    return None


def _px(im) -> list:
    b = im.tobytes()
    return list(zip(b[0::3], b[1::3], b[2::3]))


def crop_art(src: Path, box: "tuple[int, int, int, int]", out: Path, cut: bool = False) -> None:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    with Image.open(src) as im:
        x, y, w, h = box
        im = im.convert("RGB").crop((max(0, x), max(0, y), min(im.width, x + w), min(im.height, y + h)))
    if cut and im.width > 12 and im.height > 12:
        m = 4
        W, H = im.size
        med = lambda b: tuple(sorted(px)[len(px) // 2] for px in zip(*_px(im.crop(b))))
        g = Image.new("RGB", (2, 2))
        g.putdata([med((0, 0, m, m)), med((W - m, 0, W, m)), med((0, H - m, m, H)), med((W - m, H - m, W, H))])
        d = ImageChops.difference(im, g.resize((W, H), Image.BILINEAR))
        r, gg, b = d.split()
        d = ImageChops.lighter(ImageChops.lighter(r, gg), b).filter(ImageFilter.GaussianBlur(.6))
        core = d.point(lambda v: 255 if v > 26 else 0).filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.MinFilter(5))
        pad = Image.new("L", (W + 2, H + 2), 0)
        pad.paste(core, (1, 1))
        ImageDraw.floodfill(pad, (0, 0), 128)
        solid = pad.crop((1, 1, W + 1, H + 1)).point(lambda v: 0 if v == 128 else 255).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(.8))
        im = im.convert("RGBA")
        im.putalpha(ImageChops.lighter(solid, d.point(lambda v: max(0, min(255, int((v - 7) * 11))))))
    im.save(out)


def _ink_src(im, b) -> "tuple[tuple, list] | None":
    from PIL import Image, ImageChops
    x0, y0, x1, y1 = max(0, b[0]), max(0, b[1]), min(im.width, b[2]), min(im.height, b[3])
    if x1 - x0 < 4 or y1 - y0 < 4:
        return None
    c = im.crop((x0, y0, x1, y1))
    W, H = c.size
    edge = [v for q in ((0, 0, W, 2), (0, H - 2, W, H), (0, 0, 2, H), (W - 2, 0, W, H)) for v in _px(c.crop(q))]
    bg = tuple(sorted(v)[len(edge) // 2] for v in zip(*edge))
    r, g, u = ImageChops.difference(c, Image.new("RGB", c.size, bg)).split()
    d = ImageChops.lighter(ImageChops.lighter(r, g), u)
    top = d.getextrema()[1]
    if top < 40:
        return None
    return _rows(d.point(lambda v: 255 if v > top * .5 else 0), x0, y0)


def _rows(mask, x0: int, y0: int) -> "tuple[tuple, list] | None":
    from PIL import Image
    bb = mask.getbbox()
    if not bb:
        return None
    prof = list(mask.crop((bb[0], 0, bb[2], mask.height)).resize((1, mask.height), Image.BOX).tobytes())
    rows, start = [], None
    for y, v in enumerate(prof + [0]):
        if v and start is None:
            start = y
        elif not v and start is not None:
            if rows and start - rows[-1][1] < 3:
                rows[-1][1] = y
            else:
                rows.append([start, y])
            start = None
    rows = [r for r in rows if r[1] - r[0] > 3]
    return (bb[0] + x0, bb[1] + y0, bb[2] + x0, bb[3] + y0), [(a + y0, b + y0) for a, b in rows]


FIT_SET = r"""([i,s]) => { const e=document.querySelectorAll('[data-ink]')[i]; e.style.cssText+=';position:absolute;margin:0;white-space:nowrap;transform:none;width:auto;height:auto;right:auto;bottom:auto';
 for(const k in s) e.style.setProperty(k,s[k]); }"""


def fit_ink(page, src: Path, notes: list) -> int:
    import io
    from PIL import Image
    els = page.evaluate(r"""() => [...document.querySelectorAll('[data-ink]')].map(e=>{const c=getComputedStyle(e),r=e.getBoundingClientRect(),L=e.innerHTML.split(/<br\s*\/?>/i);
      return {b:e.dataset.ink.split(',').map(v=>Math.round(+v)),s:parseFloat(c.fontSize),lh:parseFloat(c.lineHeight)||parseFloat(c.fontSize)*1.35,ls:parseFloat(c.letterSpacing)||0,x:r.x,y:r.y,n:L.length,ch:Math.max(...L.map(s=>s.replace(/<[^>]+>/g,'').length)),t:e.textContent.trim().slice(0,16)};})""")
    if not els:
        return 0
    im = Image.open(src).convert("RGB")
    live = []
    for i, e in enumerate(els):
        want = _ink_src(im, e["b"]) if len(e["b"]) == 4 else None
        if not want:
            notes.append(f"원본에서 글자를 찾지 못해 적은 자리 그대로 둠: {e['t']}")
            continue
        e.update(i=i, want=want, s0=e["s"], x=want[0][0], y=want[0][1])
        live.append(e)
    tag = page.add_style_tag(content=INK_CSS + "[data-ink]{visibility:hidden!important}.x-on,.x-on *{visibility:visible!important}body *{visibility:hidden}")
    for turn in range(16):
        todo = [e for e in live if not e.get("fit")]
        if not todo:
            break
        for e in todo:
            page.evaluate(FIT_SET, [e["i"], {"left": f"{e['x']:.2f}px", "top": f"{e['y']:.2f}px", "font-size": f"{e['s']:.2f}px", "line-height": f"{e['lh']:.2f}px", "letter-spacing": f"{e['ls']:.3f}px"}])
        for e in todo:
            q = page.evaluate("i => { document.querySelectorAll('.x-on').forEach(e=>e.classList.remove('x-on')); const e=document.querySelectorAll('[data-ink]')[i]; e.classList.add('x-on'); const r=e.getBoundingClientRect(); return [r.x,r.y,r.right,r.bottom]; }", e["i"])
            vw = page.viewport_size
            c = (max(0, int(q[0]) - 6), max(0, int(q[1]) - 6), min(vw["width"], int(q[2]) + 8), min(vw["height"], int(q[3]) + 8))
            if c[2] - c[0] < 4 or c[3] - c[1] < 4:
                continue
            shot = Image.open(io.BytesIO(page.screenshot(clip={"x": c[0], "y": c[1], "width": c[2] - c[0], "height": c[3] - c[1]}, scale="css"))).convert("L")
            got = _rows(shot.point(lambda v: 255 if v < 128 else 0), c[0], c[1])
            if not got:
                continue
            (wb, wr), (gb, gr) = e["want"], got
            e["err"] = max(abs(a - b) for a, b in zip(wb, gb))
            if e["err"] <= 1:
                e["fit"] = True
                continue
            if turn < 8 and (len(wr) == e["n"] == len(gr) or e["n"] == 1):
                hw, hg = (wr[0][1] - wr[0][0], gr[0][1] - gr[0][0]) if e["n"] > 1 else (wb[3] - wb[1], gb[3] - gb[1])
                e["s"] = max(e["s0"] * .7, min(e["s0"] * 1.4, e["s"] * max(.85, min(1.18, hw / max(hg, 1))) ** .7))
                if e["n"] > 1:
                    e["lh"] += ((wr[-1][0] - wr[0][0]) - (gr[-1][0] - gr[0][0])) / (e["n"] - 1)
            e["ls"] = max(-.12 * e["s"], min(.2 * e["s"], e["ls"] + ((wb[2] - wb[0]) - (gb[2] - gb[0])) / max(e["ch"], 1) * .8))
            e["x"] += ((wb[0] + wb[2]) - (gb[0] + gb[2])) / 2
            e["y"] += wb[1] - gb[1]
    for e in live:
        if e.get("err", 99) > 8:
            notes.append(f"글자 폭이나 자리가 원본과 {round(e.get('err', 99))}px쯤 다름: {e['t']}")
    tag.evaluate("e => e.remove()")
    page.evaluate("() => document.querySelectorAll('.x-on').forEach(e=>e.classList.remove('x-on'))")
    return len(live)
