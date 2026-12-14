/* RIFFLE hydrograph: daily flow of one episode window on a log axis, with the thresholds the reader switches on
   (low-flow zones for the time of year; 7Q2 and 7Q10 of the gage as horizontal lines), the report dates, and two
   strips underneath (flow level at the gage, Drought Monitor level of the basin).

   Data contract (assets/data/gage/<site>.json, engine/09_build_site.py):
     u, n   [[startDay, base64], ...]  daily flow segments, USGS and NWM, unsigned 16 bit on a log scale
     thr    base64, 366 x 6 values: day-of-year thresholds of the 7-day flow at percentiles RIFFLE.meta.qs
     usdm   one digit per weekly map (0 none, 1 D0 ... 5 D4), first map on day RIFFLE.meta.week0
   Days count from 2000-01-01 (UTC). Flows are cubic feet per second.

   draw(box, P, opt): opt.show = {p20, p5, q2, q10} says which thresholds are drawn (default: the two percentile
   zones); opt.nq = {q2, q10} holds the 7Q2 and 7Q10 of the gage in cfs (catalogue.js, gage fields q2 and q10). */
"use strict";
var RChart=(function(){
  var NS="http://www.w3.org/2000/svg", EPOCH=Date.UTC(2000,0,1), DAY=864e5, CMS=0.0283168466;
  var MON=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  var LEVEL=["not low","F0","F1","F2","F3","F4"], USDM=["not dry","D0","D1","D2","D3","D4"];
  var RAMP=["#3a4353","#ffff00","#fcd37f","#ffaa00","#e60000","#a31c1c"];
  var C={grid:"#242c3a",axis:"#2f3949",ink:"#e9edf3",ink2:"#9aa5b3",obs:"#338ced",nwm:"#00a888",gold:"#f2b705",surface:"#141a24",q2:"#c9a0ff",q10:"#ff8fc0"};
  var SHOW={p20:true,p5:true,q2:false,q10:false};
  function known(v){ return v!==null&&v!==undefined&&!isNaN(v); }

  function decode(b64,enc){
    var s=atob(b64), n=s.length>>1, out=new Float64Array(n), span=enc.hi-enc.lo;
    for(var i=0;i<n;i++){
      var c=s.charCodeAt(2*i)|(s.charCodeAt(2*i+1)<<8);
      out[i]= c===0?NaN:(c===1?0:Math.pow(10,enc.lo+(c-2)/65533*span));
    }
    return out;
  }
  /* daily values for days w0..w1 from the stored segments */
  function slice(segs,w0,w1,enc){
    var out=new Float64Array(w1-w0+1); out.fill(NaN);
    (segs||[]).forEach(function(sg){
      if(!sg._v) sg._v=decode(sg[1],enc);
      var a=Math.max(w0,sg[0]), b=Math.min(w1,sg[0]+sg._v.length-1);
      for(var d=a;d<=b;d++) out[d-w0]=sg._v[d-sg[0]];
    });
    return out;
  }
  function roll7(a){
    var out=new Float64Array(a.length);
    for(var i=0;i<a.length;i++){
      var s=0,n=0;
      for(var k=Math.max(0,i-6);k<=i;k++){ if(!isNaN(a[k])){ s+=a[k]; n++; } }
      out[i]= n>=5 ? s/n : NaN;
    }
    return out;
  }
  function doy(day){ var t=new Date(EPOCH+day*DAY); return Math.round((t-Date.UTC(t.getUTCFullYear(),0,1))/DAY)+1; }
  /* 0 not low, 1 F0 ... 5 F4, -1 unknown. qs = [2,5,10,20,30,50]; strict comparison so that a value tied with the
     threshold (zero flow on a stream that is often dry) is not called low */
  function level(q7,thr,d){
    if(isNaN(q7)||!thr) return -1;
    var o=(doy(d)-1)*6;
    if(isNaN(thr[o+3])) return -1;
    if(q7<thr[o]) return 5; if(q7<thr[o+1]) return 4; if(q7<thr[o+2]) return 3;
    if(q7<thr[o+3]) return 2; if(q7<thr[o+4]) return 1; return 0;
  }
  function usdmAt(str,week0,d){
    if(!str) return -1;
    var j=Math.floor((d-week0)/7);
    return (j<0||j>=str.length)?-1:(str.charCodeAt(j)-48);
  }
  function fmtDay(d){ var t=new Date(EPOCH+d*DAY); return t.getUTCDate()+" "+MON[t.getUTCMonth()]+" "+t.getUTCFullYear(); }
  function isoDay(d){ return new Date(EPOCH+d*DAY).toISOString().slice(0,10); }
  function fmtQ(v,unit){
    if(v===null||isNaN(v)) return "no data";
    if(unit==="cms") v*=CMS;
    var s= v===0?"0":(v>=100?Math.round(v).toLocaleString("en-US"):(v>=10?v.toFixed(1):(v>=1?v.toFixed(2):v.toPrecision(2))));
    return s+(unit==="cms"?" m³/s":" cfs");
  }
  function el(tag,attrs,parent){
    var e=document.createElementNS(NS,tag);
    for(var k in attrs) e.setAttribute(k,attrs[k]);
    if(parent) parent.appendChild(e);
    return e;
  }
  function text(parent,x,y,str,attrs){
    var t=el("text",Object.assign({x:x,y:y,fill:C.ink2,"font-size":"11","font-family":"Segoe UI, system-ui, sans-serif"},attrs||{}),parent);
    t.textContent=str; return t;
  }

  /* everything derived from one gage file for one window */
  function prepare(gf,w0,w1,meta){
    var obs=slice(gf.u,w0,w1,meta.enc), nwm=gf.n?slice(gf.n,w0,w1,meta.enc):null;
    if(!gf._thr&&gf.thr) gf._thr=decode(gf.thr,meta.enc);
    var q7=roll7(obs), n=obs.length, lev=new Int8Array(n), us=new Int8Array(n), t20=new Float64Array(n), t5=new Float64Array(n);
    var i;
    for(i=0;i<n;i++){
      var d=w0+i, o=(doy(d)-1)*6;
      lev[i]=level(q7[i],gf._thr,d);
      us[i]=usdmAt(gf.usdm,meta.week0,d);
      t20[i]=gf._thr?gf._thr[o+3]:NaN; t5[i]=gf._thr?gf._thr[o+1]:NaN;
    }
    var hasThr=false;
    for(i=0;i<n&&!hasThr;i++) hasThr=!isNaN(t20[i]);
    return {w0:w0,w1:w1,obs:obs,nwm:nwm,q7:q7,lev:lev,usdm:us,t20:t20,t5:t5,hasThr:hasThr};
  }

  function draw(box,P,opt){
    box.innerHTML="";
    var W=Math.max(box.clientWidth,320), H=Math.max(box.clientHeight,180), unit=opt.unit||"cfs", k=unit==="cms"?CMS:1;
    var m={l:66,r:72,t:16,b:54}, pw=W-m.l-m.r, ph=H-m.t-m.b, n=P.obs.length;
    var svg=el("svg",{viewBox:"0 0 "+W+" "+H,role:"img","aria-label":opt.label||"Daily streamflow"},box);
    var on=opt.show||SHOW, nq=opt.nq||{};       /* on: the thresholds to draw */
    /* y domain: positive values of both series and of the thresholds that are switched on */
    var lo=Infinity, hi=0, i;
    function see(a){ if(!a) return; for(var j=0;j<a.length;j++){ var v=a[j]; if(v>0){ if(v<lo) lo=v; if(v>hi) hi=v; } } }
    see(P.obs); see(P.nwm);
    if(P.hasThr){ if(on.p5) see(P.t5); if(on.p20) see(P.t20); }
    if(hi>0){ if(on.q2) see([nq.q2]); if(on.q10) see([nq.q10]); }
    if(!(hi>0)){
      var msg=document.createElement("div"); msg.className="msg";
      msg.textContent="No daily flow at this gage in the window of this episode.";
      box.appendChild(msg); return;
    }
    lo=Math.max(lo,hi/1e5);
    var ly0=Math.log10(lo*k)-0.08, ly1=Math.log10(hi*k)+0.08;
    if(ly1-ly0<0.6){ var mid=(ly0+ly1)/2; ly0=mid-0.3; ly1=mid+0.3; }
    function X(i){ return m.l+(n>1?i/(n-1):0.5)*pw; }
    function Y(v){ var u=v*k; if(!(u>0)) return m.t+ph; var y=m.t+ph-(Math.log10(u)-ly0)/(ly1-ly0)*ph; return Math.min(Math.max(y,m.t),m.t+ph); }

    /* grid and y ticks */
    var decades=ly1-ly0, mult=decades>3.2?[1]:(decades>1.4?[1,3]:[1,2,5]);
    for(var p=Math.floor(ly0);p<=Math.ceil(ly1);p++){
      mult.forEach(function(mm){
        var v=mm*Math.pow(10,p), lv=Math.log10(v);
        if(lv<ly0||lv>ly1) return;
        var y=m.t+ph-(lv-ly0)/(ly1-ly0)*ph;
        el("line",{x1:m.l,x2:m.l+pw,y1:y,y2:y,stroke:C.grid,"stroke-width":1},svg);
        text(svg,m.l-7,y+3.5,v>=1?v.toLocaleString("en-US"):String(+v.toPrecision(1)),{"text-anchor":"end","font-variant-numeric":"tabular-nums"});
      });
    }
    text(svg,m.l-7,m.t-5,unit==="cms"?"m³/s":"cfs",{"text-anchor":"end",fill:C.ink2,"font-size":"10.5"});

    /* x ticks */
    var span=n, step=span<=430?1:(span<=1300?3:(span<=2800?6:12));
    var t0=new Date(EPOCH+P.w0*DAY), yy=t0.getUTCFullYear(), mo=t0.getUTCMonth();
    for(var q=0;q<400;q++){
      var d=Math.round((Date.UTC(yy,mo,1)-EPOCH)/DAY);
      if(d>P.w1) break;
      if(d>=P.w0 && mo%step===0){
        var x=X(d-P.w0);
        el("line",{x1:x,x2:x,y1:m.t,y2:m.t+ph,stroke:C.grid,"stroke-width":1},svg);
        text(svg,x,H-6,(mo===0||step===12)?String(yy):MON[mo]+(q===0||d-P.w0<40?" "+yy:""),{"text-anchor":"middle",fill:mo===0?C.ink:C.ink2});
      }
      mo++; if(mo>11){ mo=0; yy++; }
    }

    /* the period of the reports */
    if(opt.d0!==undefined){
      var xa=X(Math.max(opt.d0,P.w0)-P.w0), xb=X(Math.min(opt.d1,P.w1)-P.w0);
      el("rect",{x:xa-1,y:m.t,width:Math.max(xb-xa,0)+2,height:ph,fill:C.gold,opacity:0.07},svg);
    }
    /* low-flow zones for the time of year */
    function zone(arr,fill){
      var dstr="", open=false, start=0;
      for(i=0;i<=n;i++){
        var ok=i<n&&arr[i]>0;
        if(ok&&!open){ dstr+="M"+X(i).toFixed(1)+","+(m.t+ph)+"L"+X(i).toFixed(1)+","+Y(arr[i]).toFixed(1); open=true; start=i; }
        else if(ok){ dstr+="L"+X(i).toFixed(1)+","+Y(arr[i]).toFixed(1); }
        else if(open){ dstr+="L"+X(i-1).toFixed(1)+","+(m.t+ph)+"Z"; open=false; }
      }
      if(dstr) el("path",{d:dstr,fill:fill,stroke:"none"},svg);
    }
    var marks=[];                      /* labels in the right margin, one per threshold shown */
    if(P.hasThr){
      if(on.p20){ zone(P.t20,"rgba(252,211,127,0.13)"); marks.push({y:Y(P.t20[n-1]),t:"20th pct",fill:"rgba(252,211,127,0.45)"}); }
      if(on.p5){ zone(P.t5,"rgba(230,0,0,0.17)"); marks.push({y:Y(P.t5[n-1]),t:"5th pct",fill:"rgba(230,0,0,0.55)"}); }
    }
    el("line",{x1:m.l,x2:m.l+pw,y1:m.t+ph,y2:m.t+ph,stroke:C.axis,"stroke-width":1},svg);
    /* 7Q2 and 7Q10 of the gage: one value for the whole year, so a horizontal line. A statistic of zero lies on
       the baseline, where the log axis puts zero flow. */
    function refline(v,stroke,dash,label){
      if(!known(v)) return;
      var y=Y(v);
      el("line",{x1:m.l,x2:m.l+pw,y1:y,y2:y,stroke:stroke,"stroke-width":1.5,"stroke-dasharray":dash},svg);
      marks.push({y:y,t:v>0?label:label+" = 0",stroke:stroke,dash:dash});
    }
    if(on.q2) refline(nq.q2,C.q2,"7 4","7Q2");
    if(on.q10) refline(nq.q10,C.q10,"2 3","7Q10");
    marks.sort(function(a,b){ return a.y-b.y; });
    for(i=1;i<marks.length;i++){ if(marks[i].y-marks[i-1].y<12) marks[i].y=marks[i-1].y+12; }
    if(marks.length&&marks[marks.length-1].y>m.t+ph){
      marks[marks.length-1].y=m.t+ph;
      for(i=marks.length-2;i>=0;i--){ if(marks[i+1].y-marks[i].y<12) marks[i].y=marks[i+1].y-12; }
    }
    /* each label carries the key of its threshold, because close labels are moved apart and no longer sit on their line */
    marks.forEach(function(k){
      var x=m.l+pw+4;
      if(k.fill) el("rect",{x:x,y:k.y-3.5,width:8,height:7,rx:1.5,fill:k.fill},svg);
      else el("line",{x1:x,x2:x+9,y1:k.y,y2:k.y,stroke:k.stroke,"stroke-width":1.5,"stroke-dasharray":k.dash==="7 4"?"4 2":k.dash},svg);
      text(svg,x+12,k.y+3.5,k.t,{fill:C.ink2,"font-size":"10.5"});
    });

    /* series */
    function line(arr,stroke,dash){
      var dstr="", pen=false;
      for(i=0;i<n;i++){
        if(isNaN(arr[i])){ pen=false; continue; }
        dstr+=(pen?"L":"M")+X(i).toFixed(1)+","+Y(arr[i]).toFixed(1); pen=true;
      }
      if(dstr){ var a={d:dstr,fill:"none",stroke:stroke,"stroke-width":2,"stroke-linejoin":"round","stroke-linecap":"round"};
        if(dash) a["stroke-dasharray"]=dash; el("path",a,svg); }
    }
    if(P.nwm) line(P.nwm,C.nwm,"6 4");
    line(P.obs,C.obs);

    /* reports */
    (opt.reports||[]).forEach(function(r){
      if(r.day<P.w0||r.day>P.w1) return;
      var x=X(r.day-P.w0);
      el("path",{d:"M"+(x-5)+","+(m.t-9)+"L"+(x+5)+","+(m.t-9)+"L"+x+","+(m.t-1)+"Z",fill:C.gold,stroke:C.surface,"stroke-width":1},svg);
    });

    /* strips: flow level at the gage, Drought Monitor level of the basin */
    function strip(arr,y,label,names){
      text(svg,m.l-7,y+8,label,{"text-anchor":"end","font-size":"10.5"});
      el("rect",{x:m.l,y:y,width:pw,height:9,fill:"#0e1219"},svg);
      var s=0;
      for(i=1;i<=n;i++){
        if(i===n||arr[i]!==arr[s]){
          if(arr[s]>0){
            var x0=X(s)-(s?pw/(n-1)/2:0), x1=X(i-1)+(i<n?pw/(n-1)/2:0);
            el("rect",{x:x0.toFixed(1),y:y,width:Math.max(x1-x0,0.6).toFixed(1),height:9,fill:RAMP[arr[s]]},svg);
          }
          s=i;
        }
      }
    }
    var sy=m.t+ph+8;
    strip(P.lev,sy,"Flow level");
    strip(P.usdm,sy+13,"USDM");

    /* hover layer: crosshair on the nearest day, one tooltip for every series */
    var cross=el("line",{y1:m.t,y2:sy+22,stroke:C.ink2,"stroke-width":1,opacity:0},svg);
    var dot1=el("circle",{r:4,fill:C.obs,stroke:C.surface,"stroke-width":2,opacity:0},svg);
    var dot2=el("circle",{r:4,fill:C.nwm,stroke:C.surface,"stroke-width":2,opacity:0},svg);
    var tip=document.createElement("div"); tip.className="charttip"; box.appendChild(tip);
    var hit=el("rect",{x:m.l,y:0,width:pw,height:H,fill:"transparent",tabindex:0},svg);
    function row(cls,label,value){
      var r=document.createElement("div"); r.className="r";
      if(cls!==null){ var ic=document.createElement("i"); if(cls) ic.className=cls; r.appendChild(ic); }
      var a=document.createElement("span"); a.textContent=label; r.appendChild(a);
      var b=document.createElement("b"); b.textContent=value; r.appendChild(b);
      return r;
    }
    function show(i){
      i=Math.min(Math.max(i,0),n-1);
      var x=X(i), d=P.w0+i;
      cross.setAttribute("x1",x); cross.setAttribute("x2",x); cross.setAttribute("opacity",0.7);
      if(!isNaN(P.obs[i])){ dot1.setAttribute("cx",x); dot1.setAttribute("cy",Y(P.obs[i])); dot1.setAttribute("opacity",1); } else dot1.setAttribute("opacity",0);
      if(P.nwm&&!isNaN(P.nwm[i])){ dot2.setAttribute("cx",x); dot2.setAttribute("cy",Y(P.nwm[i])); dot2.setAttribute("opacity",1); } else dot2.setAttribute("opacity",0);
      tip.textContent="";
      var dd=document.createElement("div"); dd.className="d"; dd.textContent=fmtDay(d); tip.appendChild(dd);
      tip.appendChild(row("", "USGS observed", fmtQ(P.obs[i],unit)));
      if(P.nwm) tip.appendChild(row("nwm","NWM v3.0", fmtQ(P.nwm[i],unit)));
      if(P.hasThr&&on.p20) tip.appendChild(row("z20","20th pct, 7-day", fmtQ(P.t20[i],unit)));
      if(P.hasThr&&on.p5) tip.appendChild(row("z5","5th pct, 7-day", fmtQ(P.t5[i],unit)));
      if(on.q2&&known(nq.q2)) tip.appendChild(row("q2","7Q2", fmtQ(nq.q2,unit)));
      if(on.q10&&known(nq.q10)) tip.appendChild(row("q10","7Q10", fmtQ(nq.q10,unit)));
      tip.appendChild(row(null,"Flow level, 7-day", P.lev[i]<0?"unknown":LEVEL[P.lev[i]]));
      tip.appendChild(row(null,"Drought Monitor", P.usdm[i]<0?"no map":USDM[P.usdm[i]]));
      (opt.reports||[]).filter(function(r){ return Math.abs(r.day-d)<=Math.max(2,Math.round(n/260)); }).slice(0,3).forEach(function(r){
        var rp=document.createElement("div"); rp.className="rp"; rp.textContent="Report, "+fmtDay(r.day)+": "+r.title; tip.appendChild(rp);
      });
      tip.style.display="block";
      var bw=box.clientWidth, sx=bw/W, tx=x*sx+14;
      if(tx+tip.offsetWidth>bw-6) tx=x*sx-tip.offsetWidth-14;
      tip.style.left=Math.max(4,tx)+"px"; tip.style.top="8px";
    }
    function hide(){ cross.setAttribute("opacity",0); dot1.setAttribute("opacity",0); dot2.setAttribute("opacity",0); tip.style.display="none"; }
    var cur=Math.round(n/2);
    hit.addEventListener("pointermove",function(ev){
      var r=svg.getBoundingClientRect(), x=(ev.clientX-r.left)/r.width*W;
      cur=Math.round((x-m.l)/pw*(n-1)); show(cur);
    });
    hit.addEventListener("pointerleave",hide);
    hit.addEventListener("focus",function(){ show(cur); });
    hit.addEventListener("blur",hide);
    hit.addEventListener("keydown",function(ev){
      if(ev.key==="ArrowLeft"){ cur-=ev.shiftKey?30:1; show(cur); ev.preventDefault(); }
      if(ev.key==="ArrowRight"){ cur+=ev.shiftKey?30:1; show(cur); ev.preventDefault(); }
    });
  }

  /* the same values as rows (the table view of the chart, and the csv of the data package) */
  function rows(P,unit){
    var k=unit==="cms"?CMS:1, out=[], f=function(v){ return isNaN(v)?"":String(+(v*k).toPrecision(4)); };
    for(var i=0;i<P.obs.length;i++){
      out.push([isoDay(P.w0+i), f(P.obs[i]), f(P.q7[i]), P.lev[i]<0?"":LEVEL[P.lev[i]], f(P.t20[i]), f(P.t5[i]),
                P.usdm[i]<0?"":USDM[P.usdm[i]], P.nwm?f(P.nwm[i]):""]);
    }
    return out;
  }
  function header(unit){ var u=unit==="cms"?"cms":"cfs";
    return ["date","usgs_"+u,"usgs_7day_"+u,"flow_level","p20_7day_"+u,"p05_7day_"+u,"usdm_basin","nwm_v3_retro_"+u]; }
  function table(box,P,unit){
    box.innerHTML="";
    var w=document.createElement("div"); w.className="tablewrap";
    var t=document.createElement("table"), h=t.createTHead().insertRow();
    ["Date","USGS","7-day mean","Flow level","20th pct","5th pct","Drought Monitor","NWM v3.0"].forEach(function(c){ var th=document.createElement("th"); th.textContent=c+(/USGS|mean|pct|NWM/.test(c)?" ("+(unit==="cms"?"m³/s":"cfs")+")":""); h.appendChild(th); });
    var b=t.createTBody();
    rows(P,unit).forEach(function(r){ var tr=b.insertRow(); r.forEach(function(c){ tr.insertCell().textContent=c===""?"-":c; }); });
    w.appendChild(t); box.appendChild(w);
  }

  return {draw:draw,table:table,prepare:prepare,rows:rows,header:header,fmtDay:fmtDay,isoDay:isoDay,fmtQ:fmtQ,LEVEL:LEVEL,USDM:USDM,RAMP:RAMP,SHOW:SHOW};
})();
