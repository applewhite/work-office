/* 회사 지도의 도트 그림. 상태(state)를 받아 그리기만 하고, 서버와 버튼은 company.js가 맡는다.
   로봇, 대표, 책상, 고양이 그림은 사무실 화면(office.html)과 같다. */
const MAP=(()=>{
'use strict';
const W=466,H=292,K=4,M=5,RW=144,GAP=12,RH=96,TOP=4,STRIP=220,INK='#101630',LIME='#E1FC59',SPEED=66;
const ROOMS=['고객 응대','블로그','영상','자산관리','기업분석','내 부서'],BOSS='대표 책상',CHECK='검증 담당';
const $=id=>document.getElementById(id),mk=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c};
const R=(c,col,a,b,w,h)=>{c.fillStyle=col;c.fillRect(Math.round(a),Math.round(b),w,h)};
const cv=$('c'),x=cv.getContext('2d'),off=mk(W,H),g=off.getContext('2d');cv.width=W*K;cv.height=H*K;x.imageSmoothingEnabled=false;
let bg,DESK='#DDA872',FLOOR='#E8D7BD';
const shade=(h,k)=>'#'+[1,3,5].map(i=>{const v=parseInt(h.slice(i,i+2),16);return Math.round(k<0?v*(1+k):v+(255-v)*k).toString(16).padStart(2,'0')}).join('');

/* ── 직원의 색과 머리 장식 ── */
const PAL=[['#244AFF','#1836C4'],['#F26B3A','#C24E22'],['#0E9F8A','#0A7668'],['#7C4DFF','#5A33C9'],['#E45B7C','#B63C5C'],['#33407A','#222C58'],['#D9942B','#AE721A']];
const FACE={'접수 담당':[0,0],'견적 담당':[1,1],'답장 담당':[2,3],'검증 담당':[5,2],'글감 담당':[0,1],'글쓰기 담당':[1,3],'영상 담당':[4,3],'기록 담당':[2,0],'조사 담당':[6,1],'분석 담당':[3,0],'지침서 도우미':[6,2]};
const look=w=>{const [p,hair]=FACE[w]||[[...w].reduce((s,c)=>s+c.charCodeAt(0),0)%PAL.length,[...w].length%4];return{c:PAL[p][0],d:PAL[p][1],hair}};
function top(c,o,px,hy){if(o.hair===1){R(c,INK,px-1,hy-3,2,4);R(c,'#1F8A5B',px-5,hy-6,4,3);R(c,'#2FA86F',px+1,hy-7,4,3)}
  else if(o.hair===2){R(c,INK,px-8,hy-1,16,2);R(c,INK,px-6,hy-6,12,6);R(c,o.c,px-5,hy-5,10,3);R(c,'#fff',px-5,hy-2,10,1)}
  else if(o.hair===3){R(c,INK,px+1,hy-4,3,4);R(c,INK,px-1,hy-5,3,6);R(c,INK,px+4,hy-5,3,6);R(c,o.c,px,hy-4,1,4);R(c,o.c,px+5,hy-4,1,4);R(c,o.c,px+2,hy-3,1,2)}
  else{R(c,INK,px-1,hy-2,2,3);R(c,INK,px-2,hy-5,4,4);R(c,o.c,px-1,hy-4,2,2)}}
function robot(c,px,py,o){px=Math.round(px);py=Math.round(py);const s=o.step|0,up=o.walk&&s%2?1:0;
  if(o.out){R(c,'rgba(16,22,48,.18)',px-7,py-1,14,3);R(c,INK,px-5,py-3-(o.walk&&s%4===1?1:0),4,3);R(c,INK,px+1,py-3-(o.walk&&s%4===3?1:0),4,3)}
  const by=py-10-up;R(c,INK,px-6,by-1,12,9);R(c,o.c,px-5,by,10,7);R(c,o.d,px-5,by+5,10,2);if(o.dir==='down'||!o.dir)R(c,'#fff',px+1,by+1,3,2);
  if(o.out){const sw=o.walk?(s%2?1:-1):0;R(c,INK,px-8,by+1+sw,2,5);R(c,INK,px+6,by+1-sw,2,5)}
  const hy=by-12;top(c,o,px,hy);R(c,INK,px-8,hy+1,16,10);R(c,INK,px-7,hy,14,12);R(c,'#F6F8FF',px-7,hy+1,14,10);R(c,'#CBD5F5',px-7,hy+9,14,2);R(c,o.c,px-9,hy+4,2,4);R(c,o.c,px+7,hy+4,2,4);
  if(o.dir==='up'){R(c,'#CBD5F5',px-4,hy+4,8,1);R(c,'#CBD5F5',px-4,hy+6,8,1);return}
  const sh=o.dir==='left'?-2:o.dir==='right'?2:0;R(c,'#18204A',px-5+sh,hy+3,10,6);const e='#7FE7FF',ex=px+sh;
  if(o.happy)for(const k of [-4,1]){R(c,e,ex+k,hy+6,1,1);R(c,e,ex+k+1,hy+5,1,1);R(c,e,ex+k+2,hy+6,1,1)}
  else if(o.blink){R(c,e,ex-3,hy+6,2,1);R(c,e,ex+1,hy+6,2,1)}
  else{const dn=o.busy?1:0;R(c,e,ex-3,hy+4+dn,2,3);R(c,e,ex+1,hy+4+dn,2,3)}}
function boss(c,px,py,blink){const by=py-10,hy=by-12;R(c,INK,px-7,by-1,14,10);R(c,'#33407A',px-6,by,12,8);R(c,'#fff',px-2,by,4,6);R(c,'#244AFF',px-1,by+1,2,5);
  R(c,INK,px-7,hy,14,13);R(c,'#F3C9A5',px-6,hy+3,12,9);R(c,'#DFA981',px-6,hy+10,12,2);R(c,'#4A3128',px-6,hy+1,12,4);R(c,'#4A3128',px-7,hy+3,2,5);R(c,'#4A3128',px+5,hy+3,2,5);R(c,'#6B4A3C',px-3,hy+1,5,1);
  if(blink){R(c,INK,px-3,hy+8,2,1);R(c,INK,px+1,hy+8,2,1)}else{R(c,INK,px-3,hy+7,2,2);R(c,INK,px+1,hy+7,2,2)}R(c,'#C97F63',px-1,hy+10,2,1)}
function desk(c,px,py,col,t,busy,used){const A=used?[DESK,shade(DESK,.25),shade(DESK,-.2),shade(DESK,-.32)]:['#D3C6B4','#DDD2C3','#B8AA97','#A89A87'],L=used?INK:'#6B7090';
  R(c,'rgba(16,22,48,.16)',px-20,py+15,42,3);R(c,L,px-21,py-6,42,12);R(c,A[0],px-20,py-5,40,10);R(c,A[1],px-20,py-5,40,2);R(c,L,px-20,py+5,40,12);R(c,A[2],px-19,py+6,38,10);R(c,A[3],px-19,py+13,38,3);if(!used)return;
  if(col){R(c,INK,px-9,py-11,18,12);R(c,'#4A557F',px-8,py-10,16,10);R(c,busy&&Math.floor(t*6)%2?'#fff':col,px-1,py-6,2,2);if(busy){const k=Math.floor(t*9)%2;R(c,'#F6F8FF',px-12,py-3-k,3,3);R(c,'#F6F8FF',px+9,py-4+k,3,3)}}
  R(c,'#fff',px+13,py-3,5,6);R(c,'#C9D2EE',px+14,py-1,3,1);R(c,'#C9D2EE',px+14,py+1,3,1)}
const CAT=["..k...k............",".kak.kak...kkkk....",".kaaaaakkkkaaaakk..",".kaaaaaaaabaabaaak.","kakkakkaaabaabaaaak","kaaakaaaaaaaaaaaaak","kawwwaaaaaaaaaakkak",".kwwwwwaaaaaakaaaak","..kkkkkkkkkkkkkkkk."],CK={k:INK,a:'#F2A65A',b:'#CF7F33',w:'#FFF1DC'};
const cat=(c,a,b,t)=>{const u=Math.sin(t*2)>0?1:0;R(c,'rgba(16,22,48,.14)',a+1,b+9,19,2);CAT.forEach((r,y)=>[...r].forEach((k,i)=>{if(CK[k]){const up=u&&i>8&&y<5;R(c,CK[k],a+i,b+y-(up?1:0),1,up&&y===4?2:1)}}))};
const plant=(b,px,py)=>{R(b,'rgba(16,22,48,.15)',px-6,py-1,13,3);R(b,INK,px-5,py-9,11,9);R(b,'#E9EDFB',px-4,py-8,9,7);R(b,'#1F8A5B',px-6,py-17,5,7);R(b,'#2FA86F',px-2,py-22,5,13);R(b,'#1F8A5B',px+2,py-18,5,8);R(b,'#57C48D',px-1,py-20,1,8)};

/* ── 방 ── */
const AT={};ROOMS.forEach((k,i)=>AT[k]=[M+(i%3)*(RW+GAP),TOP+Math.floor(i/3)*(RH+12)]);AT[BOSS]=[M,STRIP];
const TINT={'고객 응대':['#CBD6F6','#C2CEF2','#B8C7F6'],'블로그':['#C6E3D8','#B7D9CC','#A3CFBE'],'영상':['#DCD0F2','#D0C2EA','#C3B2E3'],'자산관리':['#F3E3B4','#EAD8A0','#DFCA88'],'기업분석':['#F4D3C3','#ECC6B2','#E5B79F'],'내 부서':['#CFDCE4','#C2D1DB','#B1C4D0']}; // 벽, 벽 줄무늬, 깔개
const PROP={
 '고객 응대'(b,a,c){R(b,INK,a+8,c+22,44,27);for(let r=0;r<2;r++)for(let k=0;k<4;k++){R(b,'#A8683C',a+9+k*11,c+23+r*13,10,12);R(b,'#5B3519',a+10+k*11,c+24+r*13,8,9)}},
 '블로그'(b,a,c){R(b,INK,a+8,c+21,42,29);R(b,'#9A6236',a+9,c+22,40,27);const bk=['#244AFF','#F26B3A','#0E9F8A','#7C4DFF','#F4C04A','#E45B7C','#fff'];for(let s=0;s<2;s++){const y=c+23+s*13;R(b,'#6E4122',a+11,y,36,12);let p=a+12,n=s*3;while(p<a+44){const w=2+n*7%3,q=8+n*5%3;R(b,bk[(n*3+s)%7],p,y+12-q,w,q);p+=w+(n%4===3?2:0);n++}}},
 '영상'(b,a,c){R(b,INK,a+17,c+36,2,14);R(b,INK,a+11,c+44,2,6);R(b,INK,a+23,c+44,2,6);R(b,INK,a+12,c+42,12,2);R(b,INK,a+8,c+24,21,13);R(b,'#4A557F',a+9,c+25,19,11);R(b,INK,a+28,c+27,7,7);R(b,'#7FE7FF',a+30,c+29,3,3);R(b,'#E45B7C',a+11,c+27,2,2);
   R(b,INK,a+52,c+32,2,18);R(b,INK,a+47,c+49,12,2);R(b,INK,a+43,c+20,20,13);R(b,'#FFF1C9',a+44,c+21,18,11);R(b,'#FFE08A',a+44,c+28,18,4)},
 '자산관리'(b,a,c){R(b,INK,a+9,c+20,32,29);R(b,'#6F7DB4',a+10,c+21,30,26);R(b,'#8E9CCF',a+12,c+23,26,22);R(b,INK,a+20,c+29,11,11);R(b,'#E9EDFB',a+21,c+30,9,9);R(b,INK,a+25,c+31,1,7);R(b,INK,a+22,c+34,7,1);R(b,'#F4C04A',a+34,c+31,2,7)},
 '기업분석'(b,a,c){R(b,INK,a+8,c+20,24,29);for(let k=0;k<3;k++){R(b,'#8E9CCF',a+9,c+21+k*9,22,8);R(b,INK,a+17,c+24+k*9,6,2)}R(b,INK,a+41,c+22,17,17);R(b,INK,a+39,c+25,21,11);R(b,'#6FB3E0',a+42,c+23,15,15);R(b,'#2FA86F',a+44,c+25,6,5);R(b,'#2FA86F',a+50,c+31,5,5);R(b,INK,a+48,c+39,3,6);R(b,INK,a+42,c+45,15,3)},
 '내 부서'(b,a,c){for(const [p,q,w,h2] of [[8,33,20,16],[29,33,20,16],[17,20,20,13]]){R(b,INK,a+p,c+q,w,h2);R(b,'#C98B55',a+p+1,c+q+1,w-2,h2-2);R(b,'#E9C79A',a+p+w/2-2,c+q+1,4,h2-2)}}};
function paint(){bg=mk(W,H);const b=bg.getContext('2d'),line=shade(FLOOR,-.08);R(b,FLOOR,0,0,W,H);for(let r=0,y=0;y<H;y+=9,r++){R(b,line,0,y,W,1);for(let i=(r%3)*22;i<W;i+=66)R(b,line,i,y,1,9)}
  for(const k of ROOMS){const [a,c]=AT[k],[wall,dark,rug]=TINT[k];R(b,INK,a-2,c-2,RW+4,RH+1);R(b,wall,a,c,RW,42);for(let i=6;i<RW;i+=12)R(b,dark,a+i,c,1,40);R(b,'#fff',a,c+40,RW,2);R(b,dark,a,c+42,RW,1);
    R(b,'#F2E7D5',a,c+43,RW,RH-43);for(let y=c+52;y<c+RH;y+=9)R(b,'#E5D7C0',a,y,RW,1);R(b,rug,a+5,c+58,RW-10,34);R(b,wall,a+7,c+60,RW-14,30);PROP[k](b,a,c);plant(b,a+RW-60,c+51)}
  // 대표 책상이 있는 아래쪽 넓은 자리
  const w=W-M*2,c=STRIP;R(b,INK,M-2,c-2,w+4,H-c);R(b,'#DCE4FB',M,c,w,16);for(let i=6;i<w;i+=12)R(b,'#CBD6F6',M+i,c,1,15);R(b,'#8E9CCF',M,c+15,w,1);R(b,'#F2E7D5',M,c+16,w,H-c-20);for(let y=c+25;y<H-4;y+=9)R(b,'#E5D7C0',M,y,w,1);
  R(b,'#B8C7F6',196,c+22,108,44);R(b,'#DDE6FF',198,c+24,104,40);R(b,'#C9D6FC',118,c+30,66,34);R(b,'#DDE6FF',120,c+32,62,30);
  plant(b,320,c+60);plant(b,108,c+44);
  R(b,INK,398,c+20,46,36);R(b,'#9A6236',399,c+21,44,34);const bk=['#244AFF','#F26B3A','#0E9F8A','#7C4DFF','#F4C04A','#E45B7C','#fff'];for(let s=0;s<2;s++){const y=c+23+s*16;R(b,'#6E4122',401,y,40,14);let p=402,n=s*3+1;while(p<438){const z=2+n*7%3,q=9+n*5%4;R(b,bk[(n*3+s)%7],p,y+14-q,z,q);p+=z+(n%4===3?2:0);n++}}
  R(b,INK,62,c+26,26,30);R(b,'#E9EDFB',63,c+27,24,28);R(b,'#C9D2EE',63,c+45,24,10);R(b,INK,67,c+31,16,3);R(b,'#fff',68,c+20,14,12);R(b,'#8E9CCF',70,c+23,9,1);R(b,'#8E9CCF',70,c+26,7,1);R(b,'#2FA86F',82,c+38,3,2)}

/* ── 벽 게시판: 부서에 실제로 있는 것만 그린다 ── */
let ST=null;
const num=v=>parseFloat(String(v).replace(/,/g,''))||0;
function board(k){const [a0,c0]=AT[k],a=a0+92,c=c0+6,w=46,q=27,s=ST&&ST['방'][k]||{};
  R(g,INK,a-1,c-1,w+2,q+2);R(g,k==='영상'?'#1A2450':k==='블로그'||k==='내 부서'?'#D8AE7C':'#fff',a,c,w,q);if(!ST)return;
  if(k==='영상'){if((s['영상']||[]).some(v=>v['영상']))for(let i=0;i<7;i++)R(g,'#fff',a+20+i,c+7+i,1,14-i*2);else if((s['영상']||[]).length){R(g,'#8E9CCF',a+8,c+8,30,2);R(g,'#8E9CCF',a+8,c+13,24,2);R(g,'#8E9CCF',a+8,c+18,28,2)}R(g,INK,a+19,c+q+1,8,3);return}
  const sheets=(L,lit)=>L.slice(0,6).forEach((d,i)=>{const px=a+4+(i%3)*14,py=c+2+Math.floor(i/3)*12;R(g,INK,px-1,py-1,12,12);R(g,lit(d)?LIME:'#fff',px,py,10,10);R(g,INK,px+2,py+2,6,1);R(g,'#7F8BB8',px+2,py+4,6,1);R(g,'#7F8BB8',px+2,py+6,4,1)});
  if(k==='블로그')sheets(s['초안']||[],d=>d['상태']!=='승인');
  if(k==='내 부서')sheets(s['부서']||[],()=>false);
  if(k==='고객 응대'){const n=(ST['고객 응대']['메일']||[]).length;for(let i=0;i<Math.min(6,n);i++){const px=a+5+(i%3)*14,py=c+5+Math.floor(i/3)*11;R(g,INK,px-1,py-1,12,9);R(g,'#DDE6FF',px,py,10,7);R(g,INK,px+3,py+3,4,1);R(g,INK,px+1,py+1,2,1);R(g,INK,px+7,py+1,2,1)}}
  let bars=[];if(k==='자산관리'&&s['흐름'])bars=s['흐름']['달'].slice(-3).flatMap(m=>[[m['수입'],'#244AFF'],[m['지출'],'#F26B3A']]);
  if(k==='기업분석'&&s['숫자표'])bars=(s['숫자표']['줄'][0]||{'값':[]})['값'].map(v=>[num(v),INK]);
  if(bars.length){const m=Math.max(1,...bars.map(v=>v[0])),bw=Math.max(3,Math.floor((w-8)/bars.length)-2);bars.forEach(([v,col],i)=>{const h=Math.max(1,Math.round(v/m*(q-7)));R(g,col,a+4+i*(bw+2),c+q-3-h,bw,h)});R(g,'#7F8BB8',a+3,c+q-3,w-6,1)}}

/* ── 자리와 움직임 ── */
let now=0,last=0,bots={},spots=[],REPLAY=null,NAMES={},cb={},picked='',badge={};
const key=(room,who)=>who===CHECK?CHECK:room+'/'+who,seatY=room=>AT[room][1]+(room===BOSS?45:72),lane=room=>room===BOSS?STRIP-6:AT[room][1]+RH+6;
const bossAt={x:250,y:STRIP+45,out:284,room:BOSS};
function seats(){const st=ST||{'자리':{},'직원':[],'고객 응대':{},'방':{}},before=bots,desk=(st['고객 응대']['직원']||[]).filter(w=>w['사무실']!=='내 사무실'||!(st['고객 응대']['직원']||[]).some(v=>v['사무실']!=='내 사무실')),hired=new Set(st['직원'].map(s=>s['부서']+'/'+s['직원']));bots={};spots=[];
  const add=(room,who,x,out,used,name)=>{const k=key(room,who),b=before[k];spots.push({k,room,x,y:seatY(room),used,name:name||who,who});if(used){bots[k]=b&&b.room===room?b:{q:[],act:null,happy:0};Object.assign(bots[k],{k,who,room,x,y:seatY(room),out,name:name||who})}};
  for(const room of ROOMS){let L;const at=n=>n===1?[[72,108]]:n===2?[[34,71],[108,71]]:[[24,48],[72,96],[120,96]];
    if(room==='고객 응대')L=['접수','견적','답장'].map(s=>{const w=desk.find(v=>v['자리']===s);return[s+' 담당',!!w||!!REPLAY,(NAMES[s]||s+' 담당')]});
    else L=(st['자리'][room]||[]).slice(0,3).map(p=>[p['직원'],REPLAY?room!=='내 부서'||hired.has(room+'/'+p['직원']):hired.has(room+'/'+p['직원'])]);
    if(!L.length)L=[['빈자리',false]];const P=at(L.length);L.forEach(([who,used,name],i)=>add(room,who,AT[room][0]+P[i][0],AT[room][0]+P[i][1],used,name))}
  add(BOSS,CHECK,151,187,!!REPLAY||hired.has('회사 전체/'+CHECK)||desk.some(w=>w['자리']==='검증'));
  spots.push({k:BOSS,room:BOSS,x:bossAt.x,y:bossAt.y,used:true,name:'대표',boss:true});tags()}
function way(b,t){const p=[[b.x,b.y],[b.out,b.y]];if(b.room!==t.room){const l1=lane(b.room),l2=lane(t.room);p.push([b.out,l1]);if(l1!==l2){const mid=[M+RW+GAP/2,M+2*RW+GAP*1.5].sort((u,v)=>Math.abs(u-b.out)+Math.abs(u-t.out)-Math.abs(v-b.out)-Math.abs(v-t.out))[0];p.push([mid,l1],[mid,l2])}p.push([t.out,l2])}p.push([t.out,t.y+(t.room===BOSS?8:10)]);return{p,face:t.x>t.out?'right':'left'}}
const leg=(a,b)=>Math.abs(a[0]-b[0])+Math.abs(a[1]-b[1]),len=p=>p.slice(1).reduce((s,q,i)=>s+leg(q,p[i]),0);
function place(b){const a=b.act;if(!a||!a.p)return{x:b.x,y:b.y,dir:'down',talk:!!a};let d=(now-a.at)*a.v,p=a.p,back=false;const L=len(p);
  if(d>=L){if(now<a.at+L/a.v+a.hold)return{x:p.at(-1)[0],y:p.at(-1)[1],dir:a.face,out:true,paper:true,talk:true};back=true;d-=L+a.hold*a.v;p=[...p].reverse()}
  for(let i=1;i<p.length;i++){const l=leg(p[i],p[i-1]);if(d<=l||i===p.length-1){const f=l?Math.min(1,d/l):1,dx=p[i][0]-p[i-1][0],dy=p[i][1]-p[i-1][1];return{x:p[i-1][0]+dx*f,y:p[i-1][1]+dy*f,dir:Math.abs(dx)>=Math.abs(dy)?(dx>0?'right':'left'):dy>0?'down':'up',walk:true,out:true,paper:!back}}d-=l}}
function step(){for(const b of Object.values(bots)){const a=b.act;if(a&&now>=a.at+(a.p?2*len(a.p)/a.v:0)+a.hold)b.act=null;if(!b.act&&b.q.length){b.act=b.q.shift();b.act.at=now;b.act.v=SPEED*(REPLAY||b.q.length?2.6:1.3)}}}
const calm=matchMedia('(prefers-reduced-motion:reduce)');
function go(b,to,say,cls){const t=to==='대표'||to===BOSS?bossAt:Object.values(bots).find(v=>v.who===to&&v.room===b.room)||Object.values(bots).find(v=>v.who===to),w=t&&t!==b&&!calm.matches?way(b,t):null;if(b.q.length>2)b.q.shift();b.q.push({p:w&&w.p,face:w&&w.face,say,cls,hold:w?1.9:2.6})}
const short=(t,n=26)=>{t=String(t||'').split(/(?<=[.?!])\s/)[0].replace(/\.$/,'');return t.length>n?t.slice(0,n-1)+'…':t};
/* 서버의 '일'이 바뀐 것을 보고 직원을 움직인다 */
let past={},todoN={};
function follow(st){const n={};for(const t of st['정할 일'])n[t['부서']]=(n[t['부서']]||0)+1;for(const q of st['물음'])n[q['부서']]=(n[q['부서']]||0)+1;
  for(const b of Object.values(bots))b.job=null;
  for(const [room,j] of Object.entries(st['일'])){const b=bots[key(room,j['직원'])],o=past[room],same=o&&o['시작']===j['시작'],ob=same&&bots[key(room,o['직원'])];
    if(j['상태']==='하는 중'){if(b)b.job=short(j['지금']||j['일']);if(ob&&b&&ob!==b)go(ob,b.who,b.who===CHECK?'검증 부탁해요':ob.who===CHECK?'여기를 봐 주세요':'이어서 부탁해요')}
    else if(same&&o['상태']==='하는 중'&&(b||ob)){const w=b||ob;if(j['상태']==='끝남'){w.happy=now+3;if((n[room]||0)>(todoN[room]||0))go(w,'대표','대표님, 봐 주세요','ask');else go(w,null,'끝냈어요')}else go(w,null,j['상태']==='멈춤'?'멈췄어요':'이 일은 못 했어요','no')}}
  past=st['일'];todoN=n}

/* ── 그리기 ── */
const pct=(v,m)=>v/m*100+'%',BUB={};
function draw(){const t=now,items=[];g.drawImage(bg,0,0);ROOMS.forEach(board);const lit=ST&&(ST['정할 일'].length+ST['물음'].length+((ST['고객 응대']['대표에게']||[]).length))>0;
  spots.forEach((s,i)=>{const b=bots[s.k];
    if(s.boss){items.push([s.y,()=>boss(g,s.x,s.y,(t+1.7)%4.1<.14)]);items.push([s.y+17,()=>{desk(g,s.x,s.y,null,t,false,true);if(lit){g.fillStyle='rgba(225,252,89,.45)';g.fillRect(s.x-26,s.y-22,22,22);g.fillRect(s.x-23,s.y-25,16,28)}R(g,INK,s.x-16,s.y-9,2,8);R(g,INK,s.x-18,s.y-2,6,2);R(g,INK,s.x-19,s.y-15,8,7);R(g,lit?LIME:'#9AA7D6',s.x-18,s.y-14,6,5)}]);return}
    if(b){const p=b.pos=place(b),busy=!p.out&&!!b.job;items.push([p.y,()=>{robot(g,p.x,p.y,{...p,...look(b.who),step:Math.floor(t*8),busy,happy:t<b.happy,blink:(t+i*.9)%3.4<.14});if(p.paper){const q=p.dir==='left'?-13:p.dir==='right'?7:-3;R(g,INK,p.x+q-1,p.y-11,8,9);R(g,'#fff',p.x+q,p.y-10,6,7);R(g,'#7F8BB8',p.x+q+1,p.y-8,4,1);R(g,'#7F8BB8',p.x+q+1,p.y-6,4,1)}}])}
    items.push([s.y+17,()=>desk(g,s.x,s.y,b?look(b.who).c:null,t,!!b&&!b.pos.out&&!!b.job,s.used)])});
  items.push([STRIP+62,()=>cat(g,346,STRIP+52,t)]);items.sort((p,q)=>p[0]-q[0]).forEach(i=>i[1]());x.drawImage(off,0,0,W*K,H*K)}
function tags(){const L=$('tags'),el=(t,c)=>{const e=document.createElement('span');e.className=c;e.textContent=t;return e};L.textContent='';for(const s of spots){const n=spots.filter(v=>v.room===s.room).length,e=el(n>2?s.name.replace(/ 담당$/,''):s.name,'tag'+(s.used?'':' vac'));e.style.left=pct(s.x,W);e.style.top=pct(s.y+7,H);L.append(e)}}
function talk(){const L=$('bubs'),wide=L.clientWidth,want=[],live=new Set();for(const b of Object.values(bots)){const p=b.pos;if(!p)continue;let s=null,cls='',pr=0;if(b.act&&p.talk){s=b.act.say;cls=b.act.cls||'';pr=2}else if(b.job&&!p.out){s=b.job;pr=1}if(s)want.push({b,p,s,cls,pr})}
  if(REPLAY&&REPLAY.boss)want.push({b:{k:BOSS},p:bossAt,s:REPLAY.boss,cls:'ask',pr:3});
  want.sort((a,b)=>b.pr-a.pr);const used=[];
  for(const {b,p,s,cls} of want){let e=BUB[b.k];if(!e){e=BUB[b.k]=document.createElement('div');e.append('',document.createElement('i'));L.append(e)}if(e.firstChild.data!==s)e.firstChild.data=s;e.className='bub '+cls;e.hidden=false;e.style.left='0';
    const cx=p.x/W*wide,bw=e.offsetWidth,bh=e.offsetHeight,l=Math.max(4,Math.min(wide-bw-4,cx-bw/2)),y=Math.max(bh+4,(p.y-32)/W*wide),r=[l,y-bh,l+bw,y];
    if(used.some(u=>r[0]<u[2]+4&&r[2]>u[0]-4&&r[1]<u[3]+4&&r[3]>u[1]-4)){e.hidden=true;continue}used.push(r);live.add(b.k);e.style.left=l+'px';e.style.top=y+'px';e.lastChild.style.left=Math.max(9,Math.min(bw-13,cx-l-2))+'px'}
  for(const k in BUB)if(!live.has(k))BUB[k].hidden=true}
function signs(){const L=$('rooms'),had=L.contains(document.activeElement)&&document.activeElement.dataset.k;L.textContent='';for(const k of [...ROOMS,BOSS]){const [a,c]=AT[k],e=document.createElement('button'),s=document.createElement('span'),n=badge[k]||0;e.type='button';e.className='room';e.dataset.k='방 '+k;e.setAttribute('aria-pressed',String(k===picked));e.setAttribute('aria-label',`${k}${n?`, 대표가 볼 일 ${n}가지`:''}`);s.textContent=k;if(n){const b=document.createElement('b');b.textContent=n;s.append(b)}e.append(s);e.onclick=()=>cb.pick&&cb.pick(k);
    Object.assign(e.style,{left:pct(a-1,W),top:pct(c-1,H),width:pct(k===BOSS?W-M*2+2:RW+2,W),height:pct(k===BOSS?H-c-1:RH,H)});L.append(e);if(had===e.dataset.k)e.focus({preventScroll:true})}}

/* ── 하루 다시 보기: 연습 기록의 '초'에 맞춰 움직인다 ── */
function tick(){const r=REPLAY,t=now-r.at;while(r.i<r.L.length&&r.L[r.i]['초']<=t){const e=r.L[r.i++],b=bots[key(e['부서'],e['직원'])];r.boss='';if(e['직원']==='대표')r.boss=e['말'];else if(b&&e['말']){if(e['누구에게']){b.job=null;b.happy=now+2;go(b,e['누구에게'],e['말'],e['누구에게']==='대표'?'ask':'')}else b.job=e['말']}r.see(e,r.i)}
  if(r.i>=r.L.length&&t>r.L.at(-1)['초']+3){const end=r.end;stop();end()}}
function stop(){REPLAY=null;bots={};seats();if(ST){past={};follow(ST)}}
function frame(ms){requestAnimationFrame(frame);if(document.hidden||ms-last<45)return;now+=Math.min(.15,(ms-last)/1000);last=ms;if(REPLAY)tick();step();draw();talk()}
paint();seats();signs();requestAnimationFrame(frame);
return{ROOMS,BOSS,CHECK,
  set(st,names,colors){const had=ST;ST=st;NAMES=names||{};if(colors&&(colors['책상']!==DESK||colors['바닥']!==FLOOR)){DESK=colors['책상']||DESK;FLOOR=colors['바닥']||FLOOR;paint()}if(!REPLAY){seats();if(!had)past={};follow(st)}},
  pick(k,n){picked=k;badge=n;signs()},on(f){cb=f},
  replay(L,see,end){REPLAY={L,see,end,i:0,at:now+.6,boss:''};bots={};seats()},stop,get playing(){return!!REPLAY},
  face(c,who,used=true){c.width=26;c.height=24;const k=c.getContext('2d');k.clearRect(0,0,26,24);robot(k,13,26,{...look(who),dir:'down'});if(!used)c.style.filter='grayscale(1)'},
  shot(){const c=mk(W*3,H*3),k=c.getContext('2d');k.imageSmoothingEnabled=false;k.drawImage(off,0,0,W*3,H*3);return c.toDataURL('image/png')}}
})();
