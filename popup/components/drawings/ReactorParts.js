"use strict";
// The Reactor on the Mac, Windows and the iPhone (clients/ios bundles this same file).
// `new Reactor.Actor(id)`: `set(id)` springs every value to a circumstance, `hear(level)` a voice.
globalThis.Reactor=(()=>{
const TAU=Math.PI*2,TOP=-Math.PI/2,mix=(a,b,k)=>a+(b-a)*k,cl=(x,a=0,b=1)=>Math.max(a,Math.min(b,x)),sm=x=>{x=cl(x);return x*x*(3-2*x)};
const hash=(x,y=0)=>{const s=Math.sin(x*127.1+y*311.7)*43758.5453;return s-Math.floor(s)};
const noise=(x,y=0)=>{const i=Math.floor(x),j=Math.floor(y),u=sm(x-i),v=sm(y-j);return mix(mix(hash(i,j),hash(i+1,j),u),mix(hash(i,j+1),hash(i+1,j+1),u),v)};
const wrap=(x,m=TAU)=>x-m*Math.round(x/m);
// A made-up voice: phrases with gaps, syllables inside them.
const voice=(t,seed)=>{const phrase=sm((noise(t*.8+seed,seed)-.1)*6),syl=noise(t*6.4+seed*3,2),hum=noise(t*15,seed);return phrase*(.3+.75*Math.pow(syl,1.6)+.2*hum)};
const ring=(a,t,s)=>.62*noise(Math.cos(a)*2.1+t*1.7+s,Math.sin(a)*2.1-t*1.1+s)+.38*noise(Math.cos(a)*7+t*3.1,Math.sin(a)*7+s+t*2.3);

// Color. Six of them, each with one meaning; everything else is ink on ground.
const HUE={cyan:0,orange:1,violet:2,yellow:3,green:4,red:5};
const lin=c=>c<=.04045?c/12.92:((c+.055)/1.055)**2.4,gam=c=>255*cl(c<=.0031308?c*12.92:1.055*c**(1/2.4)-.055);
const lab=h=>{const[r,g,b]=[1,3,5].map(i=>lin(parseInt(h.slice(i,i+2),16)/255)),l=Math.cbrt(.4122214708*r+.5363325363*g+.0514459929*b),m=Math.cbrt(.2119034982*r+.6806995451*g+.1073969566*b),s=Math.cbrt(.0883024619*r+.2817188376*g+.6299787005*b);
  return[.2104542553*l+.793617785*m-.0040720468*s,1.9779984951*l-2.428592205*m+.4505937099*s,.0259040371*l+.7827717662*m-.808675766*s]};
const rgb=([L,a,b])=>{const l=(L+.3963377774*a+.2158037573*b)**3,m=(L-.1055613458*a-.0638541728*b)**3,s=(L-.0894841775*a-1.291485548*b)**3;
  return[gam(4.0767416621*l-3.3077115913*m+.2309699292*s),gam(-1.2684380046*l+2.6097574011*m-.3413193965*s),gam(-.0041960863*l-.7034186147*m+1.707614701*s)]};
const HEX={black:["#3fdcff","#ff9a3d","#a974ff","#ffe03a","#3fe482","#ff4a40"],white:["#0091b5","#c74600","#6a34df","#8a6d00","#0d964a","#d8281c"]};
const PAL={black:HEX.black.map(lab),white:HEX.white.map(lab)};

const SEG=10;
const DEF={b:.72,core:1,hol:0,iris:.45,spin:1,inn:0,out:0,chase:0,work:0,turn:0,call:0,full:0,brk:0,srch:0,thin:0,slash:0};
// id, name, what it does, target values, seconds before it repeats, color, color per layer (core, iris, segments, bars, arcs, dial), spring speed, color arrives from the outside
const STATES=[
["ready","Ready","The core glows orange and the rest is ink. It breathes slowly and one light drifts around it.",{},0,"orange",[1,0,0,0,0,0],8],
["name","Hears its name","It snaps inward once in cyan, so you know it caught you.",{b:1,core:1.2,iris:.9,spin:2.2},2.2,"cyan",[.9,.5,.6,.6,.7,1],14,1],
["you","You're talking","Your voice comes in from the edge in cyan. The louder you are, the deeper it reaches.",{b:1,core:.7,iris:1,spin:.6,inn:1},0,"cyan",[.45,.35,.3,1,.15,.55],11,1],
["thinking","Thinking","The center empties and violet light runs around it.",{b:.95,core:1.05,hol:1,iris:0,spin:2.8,chase:1},0,"violet",[1,.75,1,.2,.15,1],9],
["working","Working","One orange light circles it for each operation, and a segment fills for each finished step.",{b:.9,core:.85,iris:.25,spin:1.2,work:1},0,"orange",[.6,.2,1,.15,.15,.35],9],
["talking","Sunday's talking","Its voice goes out from the center in orange, the opposite of yours.",{b:1,core:1.14,iris:.6,out:1},0,"orange",[.75,.4,.55,1,.15,.35],11],
["interrupt","You interrupt","What was going out stops and falls back into the center.",{b:.95,core:.7,iris:0,spin:.2},2.4,"cyan",[.6,.4,.5,.9,.2,.5],20,1],
["your-turn","Your turn","The cyan ring empties over the 12 seconds you can answer without saying its name.",{b:.95,spin:.4,turn:1,iris:1},12,"cyan",[.45,.3,.1,.25,.1,1],9,1],
["news","It has news","Two orange waves go out before it speaks first.",{b:1,core:1.1,iris:.9},2.8,"orange",[1,.5,.7,.7,.35,.7],10],
["needs-you","It needs you","Its rings lock into yellow brackets and the core beats twice until you answer.",{b:1,call:1,spin:0,iris:1.05,core:1.12},2.4,"yellow",[1,.55,.9,1,1,.9],8],
["finished","Finished","It fills into one full ring and flashes green once.",{b:1,full:1,spin:.5,iris:.7},3.2,"green",[.9,.5,1,.5,.4,1],9],
["trouble","Something went wrong","Its rings drift out of line, shaking, in red.",{b:1,brk:1,spin:.1,hol:1,iris:.2,core:.85},0,"red",[1,.4,1,.5,.85,.35],10],
["offline","Out of reach","All color is gone. It thins out and one light keeps searching.",{b:.72,thin:1,srch:1,hol:1,iris:0,spin:.25,core:.85},0,null,null,7],
["mic-off","Mic off","Everything stops and a red line crosses it.",{b:.5,spin:0,hol:1,iris:0,slash:1,core:.95},0,null,null,11]];
const byId=Object.fromEntries(STATES.map(s=>[s[0],s]));
// One-time moves. Each starts at zero and lives on its own, so it finishes even when the circumstance has already changed.
const EVENTS={
  name:[[.01,a=>{a.sqv+=15;a.wave(1.3,.1,.6,1)}]],
  interrupt:[[.18,a=>{a.sqv+=12;a.wave(1.15,.15,.5,.8)}],[.26,a=>a.wave(1,.12,.45,.8)],[.34,a=>a.wave(.85,.1,.4,.8)]],
  news:[[.1,a=>{a.popv+=6;a.wave(.1,1.45,1.2,1.1)}],[.5,a=>{a.popv+=6;a.wave(.1,1.45,1.2,1.1)}]],
  "needs-you":[[.4,a=>{a.popv+=8;a.wave(.1,1.3,1.1,1)}],[.68,a=>{a.popv+=8;a.wave(.1,1.3,1.1,1)}]],
  finished:[[.78,a=>{a.flT=1;a.popv+=5;a.wave(.3,1.4,1.1,1.2)}]]};
// The seven turning arcs: radius, width, start, length, speed, then the bracket each becomes when it needs you.
const BR=.98,ARCS=[[.845,.009,0,1.9,1],[.845,.034,2.25,.42,1],[.845,.009,3.1,1.3,1],[.845,.034,5,.2,1],[.79,.006,1,2.6,-1.28],[.79,.006,4.2,1.5,-1.28],[.79,.02,3.75,.22,-1.28]]
  .map((v,i)=>[...v,...(i<4?[.8,.03,Math.PI/4+i*Math.PI/2-BR/2,BR]:[.715,.007,TOP+(i-4)*TAU/3,TAU/3])]);

class Actor{
  constructor(id,loops){
    const s=byId[id];this.id=id;this.loops=loops;this.p={...DEF,...s[3]};this.v=Object.fromEntries(Object.keys(DEF).map(k=>[k,0]));
    this.t=4+hash(STATES.indexOf(s))*9;this.st=0;this.sw=this.t*.8;this.r2=-this.t*.2;this.seg=0;this.mk=this.t;this.head=0;
    this.arcs=ARCS.map(a=>a[2]+this.t*.3*a[4]);this.lvl=new Array(SEG).fill(0);this.hue=Array.from({length:6},()=>new Array(6).fill(0));
    this.waves=[];this.lv=0;this.left=1;this.heard=0;this.heardAt=-9;this.ops=1;this.done=0;this.turn=12;this.moons=[0,0,0];this.sq=this.sqv=this.pop=this.popv=this.fl=this.flT=0;this.who=0;this.breath=0;this.paint(1e3)}
  // what is happening outside: a voice from 0 to 1, how many operations are running, how many steps are done, how long the turn lasts
  hear(level){this.heard=cl(level);this.heardAt=this.t}
  work(ops,done){this.ops=ops;this.done=done}
  set(id,loops=false){if(!byId[id])return;if(this.id!==id){this.id=id;this.st=0}else if(byId[id][4])this.st=0;this.loops=loops}
  wave(from,to,dur,amp){this.waves.push({from,to,dur,amp,age:0,hue:HUE[byId[this.id][5]]});if(this.waves.length>10)this.waves.shift()}
  paint(dt){const s=byId[this.id],h=HUE[s[5]];
    for(let l=0;l<6;l++){const near=s[8]?5-l:l,k=1-Math.exp(-dt*15/(1+.38*near));for(let i=0;i<6;i++)this.hue[l][i]+=((i===h?s[6][l]:0)-this.hue[l][i])*k}}
  step(dt){for(let n=Math.max(1,Math.ceil(dt/.018)),i=0;i<n;i++)this.tick(dt/n)}
  tick(dt){
    const s=byId[this.id],p=this.p,was=this.st;this.t+=dt;this.st+=dt;
    if((this.loops||this.id==="needs-you")&&s[4]&&this.st>s[4])this.st-=s[4];
    for(const[at,go]of EVENTS[this.id]||[])if(this.st>=at&&(was<at||was>this.st))go(this);
    // every value is a spring, so position and speed both carry over from whatever came before
    const to={...DEF,...s[3]},st=this.st;if(this.id==="interrupt"&&this.loops&&st<.22){to.out=1;to.core=1.1}
    const w=s[7],e=Math.exp(-w*dt);for(const q in to){const x=p[q]-to[q],c=(this.v[q]+w*x)*dt;this.v[q]=(this.v[q]-w*c)*e;p[q]=to[q]+(x+c)*e}
    for(const[q,ww,z]of[["sq",12,.7],["pop",13,.45]]){const vq=q+"v";this[vq]+=(-ww*ww*this[q]-2*z*ww*this[vq])*dt;this[q]+=this[vq]*dt}
    this.fl+=(this.flT-this.fl)*(1-Math.exp(-dt*22));this.flT*=Math.exp(-dt*2.6);
    const call=cl(p.call),spin=p.spin;
    this.sw+=dt*(.75+2.4*p.chase+.9*p.srch)*cl(spin*8,0,1);this.r2-=dt*.5*spin;this.head+=dt*11.5;
    this.mk+=dt*(.5*spin+1.6*cl(p.chase));
    ARCS.forEach((a,i)=>{this.arcs[i]+=dt*(.32*spin*a[4]*(1-call)+7*call*wrap(a[7]-this.arcs[i]))});
    const al=cl(Math.max(p.work,p.full,p.call));this.seg+=dt*(-.18*spin*(1-al)+9*al*wrap(-this.seg,TAU/SEG));
    const pg=this.id!=="working"?0:this.done%(SEG+1);
    for(let k=0;k<SEG;k++){const tg=this.id==="working"?cl(pg-k):this.id==="finished"?(this.loops&&st>s[4]-.5?0:st>.05*k?1:0):0;this.lvl[k]+=(tg-this.lvl[k])*(1-Math.exp(-dt*12))}
    this.moons=this.moons.map((m,n)=>m+((n<this.ops?1:0)-m)*(1-Math.exp(-dt*6)));
    this.left+=((this.id==="your-turn"?cl(1-st/this.turn):1)-this.left)*(1-Math.exp(-dt*(this.id==="your-turn"?7:2)));
    // a real level when there is one; a made-up voice when the sound can't be measured from here
    const live=this.t-this.heardAt<.45,raw=this.id==="you"?(live?this.heard:voice(this.t,3)):this.id==="talking"||to.out?(live?this.heard:voice(this.t,11)):0;
    this.lv+=(raw-this.lv)*(1-Math.exp(-dt*15));
    this.breath=Math.sin(this.t*1.45)*(1-cl(p.slash))*(1-cl(p.brk))*(1-call);
    for(const v of this.waves)v.age+=dt;this.waves=this.waves.filter(v=>v.age<v.dur);
    this.paint(dt);
  }
  get fill(){return this.lvl.reduce((a,b)=>a+b,0)/SEG}
}

const ink4=ground=>ground==="black"?[255,255,255]:[0,0,0];
// The color a layer has right now: what is left of the last color plus what has arrived of the next.
function tone(A,l,ground){const w=A.hue[l];let s=0,L=0,a=0,b=0;for(let i=0;i<6;i++){const k=w[i],c=PAL[ground][i];s+=k;L+=k*c[0];a+=k*c[1];b+=k*c[2]}return s<1e-4?[0,0,0,0]:[...rgb([L/s,a/s,b/s]),cl(s)]}
const arc=(g,r,a,b)=>{g.beginPath();g.arc(0,0,Math.max(0,r),a,b);g.stroke()};
const dot=(g,x,y,r)=>{g.beginPath();g.arc(x,y,Math.max(0,r),0,TAU);g.fill()};
// hollow, the core opens to a ring; the mark keeps a wider ring, so its color still shows at that size
function disc(g,x,y,r,hol,wall=.2){g.beginPath();g.arc(x,y,Math.max(0,r),0,TAU);if(hol>.003)g.arc(x,y,Math.max(0,r*(1-wall)*cl(hol)),0,TAU,true);g.fill()}
// Out of line: each ring drifts by its own slow offset and shakes in bursts.
const jolt=(A,n)=>{const k=A.p.brk;if(Math.abs(k)<.001)return[0,0,0];const u=sm((noise(A.t*1.1,40)-.42)*5),f=(q,s)=>((hash(n+q,3)-.5)*.75+(noise(n*13+q,A.t*s)-.5)*1.1*u)*k;return[f(0,4.2)*.25,f(9,4.8)*.21,f(4,3.4)*.8]};

function reactor(g,R,ground,A){
  const p=A.p,big=R>105,mid=R>55,ink=ink4(ground),dark=ground==="black",C=[0,1,2,3,4,5].map(l=>tone(A,l,ground));
  const css=(l,k,a)=>{const c=C[l],q=cl(k)*c[3];return`rgba(${mix(ink[0],c[0],q)|0},${mix(ink[1],c[1],q)|0},${mix(ink[2],c[2],q)|0},${cl(a).toFixed(3)})`};
  const P=(l,k,a,w)=>{const c=css(l,k,a);g.strokeStyle=c;g.fillStyle=c;if(w)g.lineWidth=w};
  const rad=(x,y,r0,r1,stops)=>{const c=g.createRadialGradient(x,y,r0,x,y,r1);for(const[o,s]of stops)c.addColorStop(o,s);g.fillStyle=c;dot(g,x,y,r1)};
  const inn=cl(p.inn),out=cl(p.out),act=Math.max(inn,out),call=cl(p.call),thin=cl(p.thin),full=cl(p.full),chase=cl(p.chase),work=cl(p.work),turn=cl(p.turn),b=p.b,lv=A.lv;
  // rings that travel past the Reactor fade out before the edge of the page, so none is cut off by it
  const edge=r=>sm((1.13-r)/.15);
  // waves light whatever ring they are passing
  const W=A.waves.map(v=>{const f=v.age/v.dur,o=v.to>v.from;return{r:mix(v.from,v.to,o?1-(1-f)**2:f**1.5),e:v.amp*(o?sm(f*7)*(1-f)**1.2:sm(f*4)*sm((1-f)*3.5)),h:v.hue}});
  const boost=r=>{let s=0;for(const x of W)s+=x.e*Math.exp(-(((r-x.r)/.11)**2));return Math.min(1.2,s)};
  const bD=boost(.93),bA=boost(.82),bB=boost(.64),bS=boost(.42),bI=boost(.28);

  const e0=(.1+.1*b+.22*lv+.4*A.fl+.1*A.pop)*(dark?1:.5)*(1-.8*thin);
  rad(0,0,0,R*.8,[[0,css(0,1,e0*(1+.5*C[0][3]))],[.45,css(0,1,e0*.3*(1+.5*C[0][3]))],[1,css(0,1,0)]]);
  for(let k=0;k<3;k++){
    let f=(A.t*.85+k/3)%1,r=mix(1.32,.62,f);if(inn*lv>.004){P(3,1,inn*lv*.5*Math.sin(f*Math.PI)*edge(r),R*.008);arc(g,R*r,0,TAU)}
    f=(A.t*.7+k/3)%1;r=mix(.55,1.4,f);if(out*lv>.004){P(3,1,out*lv*.55*(1-f)*Math.min(1,f*6)*edge(r),R*.01);arc(g,R*r,0,TAU)}}
  for(const x of W){const c=x.h==null?ink:rgb(PAL[ground][x.h]);g.strokeStyle=`rgba(${c[0]|0},${c[1]|0},${c[2]|0},${cl(x.e*.5*edge(x.r)).toFixed(3)})`;g.lineWidth=R*.011;arc(g,R*x.r,0,TAU)}

  const q=1-.12*A.sq+.008*A.breath;g.save();g.scale(q,q);
  // dial
  let[jx,jy,ja]=jolt(A,1);g.save();g.translate(jx*R,jy*R);g.rotate(ja*.3);g.lineCap="butt";
  const N=big?180:mid?120:60,major=big?15:mid?10:5,fill=A.fill,mv=cl(p.spin*10);
  const light=(a,span)=>{const d=((A.sw-a)%TAU+TAU)%TAU,lead=TAU-d;return Math.max(0,1-d/span,lead<.14?1-lead/.14:0)};
  for(let i=0;i<N;i++){
    const keep=i%3?1-thin:1;if(keep<.01)continue;
    const u=i/N*TAU,M=i%major===0;let tail=Math.max(light(u,1.1+.7*p.srch),chase>.01?chase*light(u+Math.PI,1.1):0)*mv*(1-call);
    let o=(M?.5:.24)*b+tail*tail*.85*mix(b,1.1,cl(p.srch)),k=tail;
    if(turn>.005){const on=cl((A.left-i/N)*N*.4+.5)*cl(A.left*60);o=mix(o,mix(.1,.98,on),turn);k=mix(k,on,turn)}
    if(full>.005){const on=cl((fill-i/N)*16+fill*fill);o=mix(o,Math.max(o,.6*on),full);k=Math.max(k,full*on)}
    if(call>.005){const z=sm(cl(Math.cos(4*(u+TOP-Math.PI/4))*1.5+.35));o=mix(o,mix(.1,.62,z),call);k=Math.max(k,call*z)}
    o=Math.max(o,A.fl*.8)+.55*bD;k=Math.max(k,bD,A.fl);
    P(5,k,o*keep,R*(big?.007:mid?.011:.02));g.beginPath();const r0=R*((M?.9:.925)+.012*bD),r1=R*(.965+.02*bD),c=Math.cos(u+TOP),s=Math.sin(u+TOP);g.moveTo(c*r0,s*r0);g.lineTo(c*r1,s*r1);g.stroke();
  }
  g.restore();
  // turning arcs; when it needs you, four of them become brackets
  [jx,jy,ja]=jolt(A,2);g.save();g.translate(jx*R,jy*R);g.rotate(ja);g.lineJoin="round";
  ARCS.forEach((v,i)=>{const heavy=v[1]>.015,br=i<4,r=R*(mix(v[0],v[5],call)+.02*bA+(br?.1*call*A.pop:0)),w=Math.max(.8,R*mix(v[1],v[6],call)),s=mix(v[3]*(1+.25*chase*Math.sin(A.t*2+v[2])),v[8],call),a=A.arcs[i],tip=br?R*.06*call:0;
    const kk=Math.max(heavy?.9:.3,br?call:0,bA),oo=mix((heavy?.9:.55)*b,br?.92+.2*bA:.34,call)+.3*bA*(1-call);
    if(thin<.997){P(4,kk,oo*(1-thin),w);g.setLineDash([]);arc(g,r,a,a+s)}
    if(thin>.003){P(4,kk,oo*thin,w);g.setLineDash([R*.02,R*.05]);arc(g,r,a,a+s);g.setLineDash([])}
    if(tip>.02){P(4,kk,oo*call,w);for(const z of[a+w/2/r,a+s-w/2/r]){const x=Math.cos(z),y=Math.sin(z);g.beginPath();g.moveTo(x*(r+w/2),y*(r+w/2));g.lineTo(x*(r-w/2-tip),y*(r-w/2-tip));g.stroke()}}});
  g.restore();
  // voice bars: yours hang from the outside in, Sunday's stand from the inside out
  [jx,jy,ja]=jolt(A,3);g.save();g.translate(jx*R,jy*R);
  if(act*lv>.01){const a=act*lv*(dark?.1:.07);rad(0,0,R*.3,R*.86,[[0,css(3,1,0)],[.5,css(3,1,a)],[1,css(3,1,0)]])}
  const B=big?132:mid?84:48,bw=R*(big?.013:mid?.019:.03),who=inn+out>.001?out/(inn+out):A.who;A.who=who;g.lineCap="round";
  for(let i=0;i<B;i++){
    const keep=i%2?1-thin:1;if(keep<.01)continue;
    const a=TOP+(i+.5)/B*TAU,n=who<.01?ring(a,A.t,3):who>.99?ring(a,A.t,20):mix(ring(a,A.t,3),ring(a,A.t,20),who),e=Math.pow(n,1.6)*2.5*lv,len=.27*cl(e);
    let r0=.64,r1=.64;r1=mix(r1,.755,inn);r0=mix(r0,.755-len-.004,inn);r0=mix(r0,.485,out);r1=mix(r1,.489+len,out);
    const cz=call>.005?call*Math.pow(cl(Math.cos(4*(a-Math.PI/4))),3):0;r0-=cz*(.075+.03*bB);r1+=cz*.02;
    const al=mix(.26*b*(i%2||!mid?1:.5),.28+.72*cl(e*1.6),act);
    const o=mix(al,mix(.08,.95,cz),call)+.6*bB*(1-.5*act);
    P(3,Math.max(act*(1-.3*cl(e-.75)),cz,bB),o*keep,bw);g.beginPath();g.moveTo(Math.cos(a)*R*r0,Math.sin(a)*R*r0);g.lineTo(Math.cos(a)*R*(r1+.0005),Math.sin(a)*R*(r1+.0005));g.stroke();
  }
  g.restore();
  // ten segments: one fills for each finished step
  [jx,jy,ja]=jolt(A,4);g.save();g.translate(jx*R,jy*R);g.rotate(ja+A.seg);g.lineCap="butt";
  const h=mix(mix(.235,.316,full),.15,call),sr=R*(.42+.025*call+.014*bS+.05*call*A.pop),lw=R*(.042+.016*A.fl-.008*call);
  for(let k=0;k<SEG;k++){
    const c=TOP+(k+.5)*TAU/SEG,d=((A.head-k)%SEG+SEG)%SEG,run=Math.max(Math.pow(1-d/SEG,2.4),d>SEG-.9?sm((d-SEG+.9)/.9):0);
    let o=.3*b*(1-.4*thin),t=Math.max(chase*run,bS,A.fl);o=mix(o,.12+run,chase);o=mix(o,.3+.5*lv,act*.8);o=mix(o,.5,call)+.5*bS;
    P(2,Math.max(t,act*.7,p.brk),o,lw);arc(g,sr,c-h,c+h);
    const f=A.lvl[k];if(f>.004){P(2,1,cl(f*5),lw);arc(g,sr,c-h,c-h+2*h*cl(f))}
  }
  g.restore();
  // one light per operation: they leave the core, circle, and come back into it
  if(work>.004)[[0,.9],[2.2,.64],[4.3,1.12]].forEach(([o,v],n)=>{const wk=work*A.moons[n],a=o+A.t*v+(1-wk)*1.6,rr=R*mix(.08,.845+n*.045,wk);if(wk<.004)return;
    for(let k=0;k<14;k++){P(2,1,wk*.6*(1-k/14),R*.014);arc(g,rr,a-(k+1)*.03,a-k*.03+.004)}
    P(2,.55,wk);dot(g,Math.cos(a)*rr,Math.sin(a)*rr,R*.026)});
  g.restore();
  // the core, behind an iris that opens to take you in and closes to think
  [jx,jy,ja]=jolt(A,5);const cx=jx*R*.4,cy=jy*R*.4,rc=R*.105*p.core*(1+.05*A.breath+.32*out*lv+.3*inn*lv+.16*A.sq+.14*A.fl+.75*A.pop);
  const open=cl(p.iris+.35*out*lv+.15*inn*lv-.5*A.sq+.25*A.pop,-.1,1.15),rin=R*mix(.185,.285,open),rout=R*.365,twist=mix(1.5,.62,open),n=big?30:mid?22:14,hol=cl(p.hol);
  g.save();g.translate(jx*R,jy*R);g.rotate(A.r2*.8+ja);g.lineCap="butt";
  for(let k=0;k<n;k++){const a=k*TAU/n,sh=chase*Math.pow(noise(k*1.7,A.t*3),2);P(1,Math.max(.5,sh*2),(.2+.3*act*lv+.5*sh+.35*bI)*mix(.5,1,b)*(1-.5*thin),R*(big?.0075:mid?.011:.02));g.beginPath();
    for(let i=0;i<=6;i++){const f=i/6,z=mix(rout,rin,f),w=a+twist*f*f;g[i?"lineTo":"moveTo"](Math.cos(w)*z,Math.sin(w)*z)}g.stroke()}
  P(1,.9,.6*mix(.45,1,b)*(1-.5*thin)+.3*bI,R*(big?.009:.014));arc(g,rin,0,TAU);
  P(1,0,.16*b,R*.006);arc(g,rout,0,TAU);g.restore();
  const lit=(1-hol)*mix(.5,1,b);
  if(lit>.004)rad(cx,cy,rc*.5,rc*2.1,[[0,css(0,1,.6*lit)],[1,css(0,1,0)]]);
  // in Sunday's own color the core is the sun, so it is all orange; in any other it stays mostly ink
  const sun=cl(A.hue[0][HUE.orange]*4);C[6]=[...C[0].slice(0,3),mix(C[0][3],1,sun)];
  P(6,mix(.16,1,Math.max(hol,sun)),mix(.5,1,b));disc(g,cx,cy,rc,hol);
  if(p.slash>.004){const sl=cl(p.slash),d=R*.62*.707*sl,red=rgb(PAL[ground][5]);g.lineCap="round";for(const[c,w]of[[dark?`rgba(0,0,0,${sl})`:`rgba(255,255,255,${sl})`,.1],[`rgba(${red.map(Math.round)},${cl(sl*2)})`,.036]]){g.strokeStyle=c;g.lineWidth=R*w;g.beginPath();g.moveTo(-d,-d);g.lineTo(d,d);g.stroke()}}
}

// The mark in the menu bar and the tray: the app icon's sun on its horizon, in four strokes. The sun has the
// strongest color in the Reactor, and the three lines under it move for everything else.
const SUN=[-.07,.93],LINES=[[.2,.93],[.55,.71],[.9,.42]],LINE=.21;
function mark(g,R,A,bar="white"){
  const p=A.p,v=A.lv,out=cl(p.out),inn=cl(p.inn),call=cl(p.call),chase=cl(p.chase),hol=cl(p.hol),ink=bar==="white"?0:255,T=tone({hue:[A.hue[0].map((_,i)=>Math.max(...A.hue.map(h=>h[i])))]},0,bar),pr=cl(Math.max(p.turn,p.work,p.full)),dim=1-.4*cl(Math.max(p.thin,p.slash));
  const P=(a,w,k=0)=>{const q=cl(T[3]*4)*k,c=`rgba(${mix(ink,T[0],q)|0},${mix(ink,T[1],q)|0},${mix(ink,T[2],q)|0},${cl(a*dim)})`;g.strokeStyle=c;g.fillStyle=c;if(w)g.lineWidth=w};
  const y=R*SUN[0],r=R*SUN[1]*Math.min(1.06,.98+.02*A.breath+.08*out*v-.12*inn*v-.1*A.sq+.4*A.pop);
  P(1,0,1);g.beginPath();g.arc(0,y,r,Math.PI,TAU);g.closePath();
  if(hol>.003){const h=r*.74*hol;g.moveTo(h,y-r*.11);g.arc(0,y-r*.11,h,TAU,Math.PI,true);g.closePath()}
  g.fill();
  const s=cl(p.turn)+cl(p.work)+cl(p.full),f=s>.004?(cl(p.turn)*A.left+(cl(p.work)+cl(p.full))*A.fill)/s:0,tint=Math.max(out,inn,chase,call,cl(p.brk));g.lineCap="round";
  LINES.forEach(([at,wide],k)=>{
    const n=noise(A.t*5+k*7,k),sway=1+.06*Math.sin(A.mk*2.4+k*1.9),half=R*Math.min(.98,mix(wide*sway*(1+v*(out*(.9*n-.2)-inn*.6*n)),.93*(1+.3*A.pop),call))-R*LINE/2,x=jolt(A,k+1)[0]*R*2.4;
    const line=(w,a,c)=>{P(a,R*LINE,c);g.beginPath();g.moveTo(x-w,R*at);g.lineTo(x+w,R*at);g.stroke()};
    line(half,mix(mix(1,.22+.78*(.5+.5*Math.cos(A.mk*2.6-k*2.1)),chase),.28,pr),tint);
    const full=cl(f*3-(2-k));if(pr*full>.004)line(half*full,pr*cl(full*4),1)});
  if(p.slash>.004){const c=rgb(PAL[bar][5]).map(Math.round),d=R*.8*cl(p.slash);g.lineCap="round";g.strokeStyle=`rgba(${c},${cl(p.slash*2)})`;g.lineWidth=R*.16;g.beginPath();g.moveTo(-d,-d);g.lineTo(d,d);g.stroke()}
}

// Runs an actor on canvases that fill their boxes, until the page hides them.
function run(actor,canvas,ground){
  const g=canvas.getContext("2d"),calm=matchMedia("(prefers-reduced-motion: reduce)");let last=performance.now();
  const frame=now=>{
    const dt=Math.min(.1,(now-last)/1000)*(calm.matches?.35:1);last=now;actor.step(dt);
    const w=canvas.clientWidth,h=canvas.clientHeight,d=Math.min(3,devicePixelRatio||1);
    if(canvas.width!==Math.round(w*d)||canvas.height!==Math.round(h*d)){canvas.width=Math.round(w*d);canvas.height=Math.round(h*d)}
    g.setTransform(d,0,0,d,0,0);g.clearRect(0,0,w,h);g.translate(w/2,h/2);reactor(g,Math.min(w,h)*.44,ground(),actor);
    requestAnimationFrame(frame)};
  requestAnimationFrame(frame)}

return{Actor,STATES,HEX,draw:reactor,mark,run};
})();
