/* RIFFLE explorer: filters on the left, gaged basins on the map, one hydrograph per episode.
   Everything is computed from assets/data/catalogue.js (var RIFFLE); the daily flow, the basin outline and the
   report text of an episode are fetched when it is opened. No server code. */
"use strict";
(function(){
  var $=function(id){ return document.getElementById(id); };
  var EPOCH=Date.UTC(2000,0,1), DAY=864e5;
  var STATES={AL:"Alabama",AZ:"Arizona",AR:"Arkansas",CA:"California",CO:"Colorado",CT:"Connecticut",DE:"Delaware",DC:"District of Columbia",
    FL:"Florida",GA:"Georgia",ID:"Idaho",IL:"Illinois",IN:"Indiana",IA:"Iowa",KS:"Kansas",KY:"Kentucky",LA:"Louisiana",ME:"Maine",MD:"Maryland",
    MA:"Massachusetts",MI:"Michigan",MN:"Minnesota",MS:"Mississippi",MO:"Missouri",MT:"Montana",NE:"Nebraska",NV:"Nevada",NH:"New Hampshire",
    NJ:"New Jersey",NM:"New Mexico",NY:"New York",NC:"North Carolina",ND:"North Dakota",OH:"Ohio",OK:"Oklahoma",OR:"Oregon",PA:"Pennsylvania",
    RI:"Rhode Island",SC:"South Carolina",SD:"South Dakota",TN:"Tennessee",TX:"Texas",UT:"Utah",VT:"Vermont",VA:"Virginia",WA:"Washington",
    WV:"West Virginia",WI:"Wisconsin",WY:"Wyoming"};
  var USDM_LONG=["no dryness","D0 abnormally dry","D1 moderate drought","D2 severe drought","D3 extreme drought","D4 exceptional drought"];
  var FLOW_LONG=["Not low","F0, 30th pct or lower","F1, 20th or lower","F2, 10th or lower","F3, 5th or lower","F4, 2nd or lower"];
  var REG_LONG=["Reference","Minimal regulation","Moderately influenced","Regulated"];
  var SIZE=[["Under 100 km²",0,100],["100 to 1,000",100,1000],["1,000 to 10,000",1000,10000],["Over 10,000 km²",10000,Infinity]];
  var LINK_SHORT=["named, gage inside the area","named, gage nearby","named, statewide report","local report, no name","regional report, no name","named water body has no gage"];
  var COUNT_RAMP=["#6b5a1e","#a8861a","#dcae12","#ffe07a"], COUNT_LAB=["1 episode","2 to 3","4 to 7","8 or more"];
  var CYAN="#4cc9f0", GREY="#5b6472";

  /* ------------------------------------------------------------------ map */
  var map=L.map("map",{preferCanvas:true,minZoom:3,maxZoom:13,zoomSnap:0.5}).setView([38.6,-96.8],5);
  var base=BASEMAPS.attach(map,"dark");
  [["states",320],["cty",340],["basin",360],["ring",450]].forEach(function(p){
    map.createPane(p[0]); map.getPane(p[0]).style.zIndex=p[1]; map.getPane(p[0]).style.pointerEvents="none";
  });
  if(window.STATESGJ) L.geoJSON(STATESGJ,{pane:"states",interactive:false,style:{color:"#4b5567",weight:1,fill:false}}).addTo(map);
  document.querySelectorAll("input[name=base]").forEach(function(r){ r.addEventListener("change",function(){ if(r.checked) base.set(r.value); }); });

  if(window.RIFFLE_MISSING||typeof RIFFLE==="undefined"){ $("nobuild").hidden=false; return; }
  $("filters").hidden=false;

  var R=RIFFLE, M=R.meta, G=R.gages.rows, I=R.impacts.rows, E=R.episodes.rows;
  function fx(t){ var o={}; t.fields.forEach(function(f,i){ o[f]=i; }); return o; }
  var gk=fx(R.gages), ik=fx(R.impacts), ek=fx(R.episodes);
  var LEVEL=["Not low","F0","F1","F2","F3","F4"], USDM=RChart.USDM, RAMP=RChart.RAMP, LINK=RPack.LINK;

  var F, V={match:[],nm:new Uint16Array(E.length),best:new Int8Array(E.length),ok:new Uint8Array(I.length),sorted:[],agg:{}};
  var S={gage:null,ep:null,limit:150,unit:"cfs",view:"chart",P:null,tok:0,opt:null,
         thr:{p20:RChart.SHOW.p20,p5:RChart.SHOW.p5,q2:RChart.SHOW.q2,q10:RChart.SHOW.q10}};   /* thresholds drawn on the hydrograph */
  var cache={gage:{},text:{},basin:{}};
  var matchLayer=L.layerGroup().addTo(map), allLayer=L.layerGroup().addTo(map), selLayer=L.layerGroup().addTo(map), placeLayer=L.layerGroup().addTo(map);
  var COUNTY={}; if(window.COUNTYGJ) COUNTYGJ.features.forEach(function(f){ COUNTY[f.properties.f]=f; });

  /* ------------------------------------------------------------------ small helpers */
  function h(tag,cls,text){ var e=document.createElement(tag); if(cls) e.className=cls; if(text!==undefined&&text!==null) e.textContent=text; return e; }
  function sw(n){ return h("span","sw "+(n<0?"lx":"l"+n)); }
  function lv(n,labels){ var s=h("span","lv"); s.appendChild(sw(n)); s.appendChild(document.createTextNode(n<0?"n/a":labels[n])); return s; }
  function num(n){ return Number(n).toLocaleString("en-US"); }
  function yearDay(y){ return Math.round((Date.UTC(y,0,1)-EPOCH)/DAY); }
  function span(a,b){ return a===b?RChart.fmtDay(a):RChart.fmtDay(a)+" to "+RChart.fmtDay(b); }
  function ord(v){
    if(v===null||v===undefined) return "n/a";
    var n=Math.round(v); if(n<1) return "below 1st";
    var s=["th","st","nd","rd"], m=n%100; return n+(s[(m-20)%10]||s[m]||s[0]);
  }
  function pp(v){ return (v===null||v===undefined)?"an unknown percentile":(Math.round(v)<1?"below the 1st percentile":"the "+ord(v)+" percentile"); }
  function area(k){ return k===null?"area unknown":num(k>=100?Math.round(k):k)+" km²"; }
  function getJSON(url){ return fetch(url).then(function(r){ if(!r.ok) throw new Error(url+" "+r.status); return r.json(); }); }
  function cached(store,key,url){
    if(!store[key]) store[key]=getJSON(url).catch(function(err){ delete store[key]; throw err; });
    return store[key];
  }
  function loadGage(site){ return cached(cache.gage,site,"assets/data/gage/"+site+".json"); }
  function loadText(chunk){ return cached(cache.text,chunk,"assets/data/text/"+chunk+".json"); }
  function loadBasin(site){ return cached(cache.basin,site,"assets/data/basin/"+site+".json"); }
  function epId(j){ return RPack.epId(G[E[j][ek.g]][gk.site],E[j][ek.d0]); }
  function flip(set,v){ if(set.has(v)) set.delete(v); else set.add(v); }

  /* ------------------------------------------------------------------ filters */
  function defaults(){
    return {y0:M.years[0],y1:M.years[1],states:new Set(),tier:new Set([1,2]),sectors:0,classes:0,conf:new Set([0,1,2]),
            link:new Set([0,1,2,3]),nrep:1,usdm:new Set(),flow:new Set(),cond:-1,nq:-1,size:new Set(),reg:new Set(),retro:false,cov:false,sort:"nrep"};
  }
  F=defaults();

  function chips(id,items,isOn,toggle){
    var box=$(id); box.textContent="";
    items.forEach(function(it){
      var c=h("span","chip"); c.tabIndex=0; c.setAttribute("role","button");
      if(it.sw!==undefined) c.appendChild(sw(it.sw));
      if(it.key) c.appendChild(h("b",null,it.key));
      c.appendChild(document.createTextNode(it.label));
      if(it.title) c.title=it.title;
      c._paint=function(){ var on=!!isOn(it.v); c.classList.toggle("on",on); c.setAttribute("aria-pressed",on?"true":"false"); };
      c._paint();
      function act(){ toggle(it.v); c._paint(); schedule(); }
      c.addEventListener("click",act);
      c.addEventListener("keydown",function(ev){ if(ev.key==="Enter"||ev.key===" "){ ev.preventDefault(); act(); } });
      box.appendChild(c);
    });
  }
  function setChips(id,key,items){ chips(id,items,function(v){ return F[key].has(v); },function(v){ flip(F[key],v); }); }
  function bitChips(id,key,table){
    chips(id,table.map(function(t,i){ return {v:i,label:t[1]}; }),function(v){ return (F[key]>>v)&1; },function(v){ F[key]^=(1<<v); });
  }

  function buildControls(){
    var y, o;
    for(y=M.years[0];y<=M.years[1];y++){ $("y-from").appendChild(new Option(y,y)); $("y-to").appendChild(new Option(y,y)); }
    var present={}; E.forEach(function(e){ present[G[e[ek.g]][gk.state]]=1; });
    Object.keys(present).sort(function(a,b){ return (STATES[a]||a).localeCompare(STATES[b]||b); }).forEach(function(s){
      o=new Option(STATES[s]||s,s); $("sel-states").appendChild(o);
    });
    setChips("ch-tier","tier",[{v:1,label:"River and streamflow"},{v:2,label:"Lake and reservoir"}]);
    bitChips("ch-sector","sectors",R.sectors);
    bitChips("ch-class","classes",R.classes);
    setChips("ch-conf","conf",[{v:0,label:"High"},{v:1,label:"Medium"},{v:2,label:"Low"}]);
    setChips("ch-link","link",LINK.map(function(k,i){ return {v:i,key:k,label:LINK_SHORT[i],title:RPack.LINKTXT[i]}; }));
    setChips("ch-usdm","usdm",USDM.map(function(k,i){ return {v:i,sw:i,label:k,title:USDM_LONG[i]}; }));
    setChips("ch-flow","flow",LEVEL.map(function(k,i){ return {v:i,sw:i,label:k,title:FLOW_LONG[i]}; }));
    setChips("ch-size","size",SIZE.map(function(s,i){ return {v:i,label:s[0]}; }));
    setChips("ch-reg","reg",REG_LONG.map(function(s,i){ return {v:i,label:s}; }));

    $("y-from").addEventListener("change",function(){ F.y0=+this.value; if(F.y1<F.y0){ F.y1=F.y0; } syncInputs(); schedule(); });
    $("y-to").addEventListener("change",function(){ F.y1=+this.value; if(F.y0>F.y1){ F.y0=F.y1; } syncInputs(); schedule(); });
    $("sel-states").addEventListener("change",function(){
      F.states=new Set(Array.prototype.filter.call(this.options,function(o){ return o.selected; }).map(function(o){ return o.value; })); schedule();
    });
    $("st-clear").addEventListener("click",function(){ F.states=new Set(); syncInputs(); schedule(); });
    $("f-nrep").addEventListener("input",function(){ F.nrep=+this.value; $("v-nrep").textContent=F.nrep; schedule(); });
    $("sel-cond").addEventListener("change",function(){ F.cond=+this.value; schedule(); });
    $("sel-nq").addEventListener("change",function(){ F.nq=+this.value; schedule(); });
    $("f-retro").addEventListener("change",function(){ F.retro=this.checked; schedule(); });
    $("f-cov").addEventListener("change",function(){ F.cov=this.checked; schedule(); });
    $("sel-sort").addEventListener("change",function(){ F.sort=this.value; S.limit=150; sortAndList(); });
    $("reset-all").addEventListener("click",function(){ F=defaults(); clearGage(true); syncInputs(); schedule(); });
    $("sel-metric").addEventListener("change",drawGages);
    ["ly-match","ly-all"].forEach(function(id){ $(id).addEventListener("change",drawGages); });
    ["ly-basin","ly-place"].forEach(function(id){ $(id).addEventListener("change",function(){ if(S.ep!==null) showOnMap(S.ep,false); }); });
    syncInputs();
  }
  function syncInputs(){
    $("y-from").value=F.y0; $("y-to").value=F.y1;
    Array.prototype.forEach.call($("sel-states").options,function(o){ o.selected=F.states.has(o.value); });
    $("f-nrep").value=F.nrep; $("v-nrep").textContent=F.nrep;
    $("sel-cond").value=F.cond; $("sel-nq").value=F.nq; $("f-retro").checked=F.retro; $("f-cov").checked=F.cov; $("sel-sort").value=F.sort;
    document.querySelectorAll(".chip").forEach(function(c){ if(c._paint) c._paint(); });
  }

  var timer=null;
  function schedule(){ clearTimeout(timer); timer=setTimeout(apply,40); }

  function apply(){
    var i, j, k, r, e, g, L, n, b, km, sz;
    var ok=V.ok, nm=V.nm, best=V.best, match=[];
    for(i=0;i<I.length;i++){
      r=I[i];
      ok[i]=(F.tier.has(r[ik.tier])&&F.conf.has(r[ik.conf])&&(!F.sectors||(r[ik.sectors]&F.sectors))&&(!F.classes||(r[ik.classes]&F.classes)))?1:0;
    }
    var dA=yearDay(F.y0), dB=yearDay(F.y1+1)-1;
    nm.fill(0); best.fill(-1);
    for(j=0;j<E.length;j++){
      e=E[j];
      if(e[ek.d0]<dA||e[ek.d0]>dB) continue;
      if(F.usdm.size&&!F.usdm.has(e[ek.upeak])) continue;
      if(F.flow.size&&!F.flow.has(e[ek.flow])) continue;
      if(F.cond>=0&&e[ek.cond]!==F.cond) continue;
      /* lowest 7-day flow against the annual statistics of the gage: 2 at or below the 7Q10, 1 at or below the 7Q2, 0 above the 7Q2 */
      if(F.nq===2&&e[ek.r10]!==1) continue;
      if(F.nq===1&&e[ek.r2]!==1) continue;
      if(F.nq===0&&e[ek.r2]!==0) continue;
      if(F.retro&&e[ek.retro]<100) continue;
      if(F.cov&&e[ek.cov]<90) continue;
      g=G[e[ek.g]];
      if(F.states.size&&!F.states.has(g[gk.state])) continue;
      if(F.reg.size&&!F.reg.has(g[gk.reg])) continue;
      if(F.size.size){
        km=g[gk.km2]; if(km===null) continue;
        sz=km<100?0:(km<1000?1:(km<10000?2:3));
        if(!F.size.has(sz)) continue;
      }
      L=e[ek.links]; n=0; b=9;
      for(k=0;k<L.length;k+=2){ if(ok[L[k]]&&F.link.has(L[k+1])){ n++; if(L[k+1]<b) b=L[k+1]; } }
      if(n===0||n<F.nrep) continue;
      nm[j]=n; best[j]=b; match.push(j);
    }
    V.match=match;
    /* per gage */
    var agg={}, seen=new Uint8Array(I.length), nrep=0;
    match.forEach(function(j){
      var e=E[j], a=agg[e[ek.g]]||(agg[e[ek.g]]={n:0,flow:-1,usdm:-1,c2:0}), L=e[ek.links];
      a.n++; if(e[ek.flow]>a.flow) a.flow=e[ek.flow]; if(e[ek.upeak]>a.usdm) a.usdm=e[ek.upeak]; if(e[ek.cond]===2) a.c2++;
      for(var k=0;k<L.length;k+=2){ if(ok[L[k]]&&F.link.has(L[k+1])&&!seen[L[k]]){ seen[L[k]]=1; nrep++; } }
    });
    V.agg=agg; V.nrep=nrep; V.ngage=Object.keys(agg).length;
    if(S.gage!==null&&!agg[S.gage]) clearGage(false);
    counters(); drawGages(); sortAndList();
  }

  function counters(){
    function put(id,n){ $(id).textContent=n?n+" active":""; }
    put("c-when",(F.y0!==M.years[0]||F.y1!==M.years[1]?1:0)+(F.states.size?1:0));
    put("c-what",(F.tier.size!==2?1:0)+(F.sectors?1:0)+(F.classes?1:0)+(F.conf.size!==3?1:0));
    var dl=!(F.link.size===4&&!F.link.has(4)&&!F.link.has(5));
    put("c-link",(dl?1:0)+(F.nrep>1?1:0));
    put("c-dry",(F.usdm.size?1:0)+(F.flow.size?1:0)+(F.cond>=0?1:0)+(F.nq>=0?1:0));
    put("c-basin",(F.size.size?1:0)+(F.reg.size?1:0)+(F.retro?1:0)+(F.cov?1:0));
    var box=$("rescount"); box.textContent="";
    box.appendChild(h("b",null,num(V.match.length))); box.appendChild(document.createTextNode(" episodes at "));
    box.appendChild(h("b",null,num(V.ngage))); box.appendChild(document.createTextNode(" gaged basins, from "));
    box.appendChild(h("b",null,num(V.nrep))); box.appendChild(document.createTextNode(" reports."));
    box.appendChild(h("br"));
    box.appendChild(document.createTextNode(M.nwm.available
      ? "NWM v3.0 retrospective extracted at "+num(M.nwm.n_gages)+" gages."
      : "USGS flow is in place. NWM v3.0 retrospective: awaiting extraction (see About)."));
  }

  /* ------------------------------------------------------------------ gages on the map */
  function gageColor(a,metric){
    if(metric==="usdm") return a.usdm<0?GREY:RAMP[a.usdm];
    if(metric==="count") return COUNT_RAMP[a.n>=8?3:(a.n>=4?2:(a.n>=2?1:0))];
    if(metric==="cond") return a.c2?CYAN:RAMP[0];
    return a.flow<0?GREY:RAMP[a.flow];
  }
  function gageRank(a,metric){ return metric==="usdm"?a.usdm:(metric==="count"?a.n:(metric==="cond"?a.c2:a.flow)); }
  function tipFor(gi,a){
    return function(){
      var d=h("div"); d.appendChild(h("b",null,G[gi][gk.name]));
      d.appendChild(h("div",null,a?(a.n+(a.n===1?" matching episode":" matching episodes")):"no matching episode"));
      return d;
    };
  }
  function drawGages(){
    var metric=$("sel-metric").value, agg=V.agg;
    matchLayer.clearLayers(); allLayer.clearLayers();
    if($("ly-all").checked){
      G.forEach(function(g,gi){
        if(agg[gi]&&$("ly-match").checked) return;
        var m=L.circleMarker([g[gk.lat],g[gk.lon]],{radius:2.2,stroke:false,fillColor:"#7b8696",fillOpacity:0.55});
        m.bindTooltip(tipFor(gi,null),{direction:"top",opacity:0.95});
        m.on("click",function(){ unlinkedPopup(gi); });
        allLayer.addLayer(m);
      });
    }
    if($("ly-match").checked){
      var ids=Object.keys(agg).map(Number);
      ids.sort(function(a,b){ return gageRank(agg[a],metric)-gageRank(agg[b],metric); });
      ids.forEach(function(gi){
        var g=G[gi], a=agg[gi];
        var m=L.circleMarker([g[gk.lat],g[gk.lon]],{radius:3.6+Math.min(3.2,Math.log(a.n)/Math.LN2*0.9),color:"#0b0e13",weight:1,
          fillColor:gageColor(a,metric),fillOpacity:0.92});
        m.bindTooltip(tipFor(gi,a),{direction:"top",opacity:0.95});
        m.on("click",function(){ selectGage(gi); });
        matchLayer.addLayer(m);
      });
    }
    placeLayer.eachLayer(function(l){ if(l.bringToFront) l.bringToFront(); });
    legend(metric);
  }
  function unlinkedPopup(gi){
    var g=G[gi], d=h("div");
    d.appendChild(h("b",null,g[gk.name]));
    d.appendChild(h("div","per","USGS "+g[gk.site]+" · "+area(g[gk.km2])));
    d.appendChild(h("div",null,V.agg[gi]?"Has matching episodes.":"No episode at this basin under the current filters."));
    L.popup().setLatLng([g[gk.lat],g[gk.lon]]).setContent(d).openOn(map);
  }
  function legend(metric){
    var box=$("maplegend"); box.textContent="";
    function key(color,label,ring){
      var k=h("div","k"), d=h("span","dt"); d.style.background=color;
      if(ring){ d.style.background="transparent"; d.style.borderColor=color; d.style.borderWidth="2px"; if(ring==="sq"){ d.style.borderRadius="2px"; } if(ring==="dash"){ d.style.borderRadius="2px"; d.style.borderStyle="dashed"; } }
      k.appendChild(d); k.appendChild(document.createTextNode(label)); box.appendChild(k);
    }
    var t={flow:"Lowest flow level",usdm:"Worst Drought Monitor level",count:"Matching episodes",cond:"Low flow, no drought on the map"}[metric];
    box.appendChild(h("div","t",t));
    if(metric==="flow"){ LEVEL.forEach(function(l,i){ key(RAMP[i],i?l+" · "+FLOW_LONG[i].split(", ")[1]:"Not low"); }); key(GREY,"No flow record"); }
    else if(metric==="usdm"){ USDM_LONG.forEach(function(l,i){ key(RAMP[i],l); }); key(GREY,"Before the first map"); }
    else if(metric==="count"){ COUNT_LAB.forEach(function(l,i){ key(COUNT_RAMP[i],l); }); }
    else { key(CYAN,"At least one such episode"); key(RAMP[0],"None"); }
    if(S.ep!==null){
      box.appendChild(h("div","t","Selected episode")).style.marginTop="6px";
      key("#f2b705","Basin of the gage","sq"); key("#b9c2cf","Counties in the reports","dash"); key("#ffffff","City in a report");
    }
  }

  /* ------------------------------------------------------------------ episode list */
  function comparator(){
    var nm=V.nm, s=F.sort;
    function recent(a,b){ return E[b][ek.d0]-E[a][ek.d0]; }
    if(s==="date") return recent;
    if(s==="pmin") return function(a,b){ var x=E[a][ek.pmin], y=E[b][ek.pmin]; if(x===null||y===null) return (x===null?1:0)-(y===null?1:0)||recent(a,b); return x-y||recent(a,b); };
    if(s==="spell") return function(a,b){ return E[b][ek.sdays]-E[a][ek.sdays]||recent(a,b); };
    if(s==="usdm") return function(a,b){ return E[b][ek.upeak]-E[a][ek.upeak]||E[b][ek.dsci]-E[a][ek.dsci]||recent(a,b); };
    if(s==="km2") return function(a,b){ return (G[E[b][ek.g]][gk.km2]||0)-(G[E[a][ek.g]][gk.km2]||0)||recent(a,b); };
    return function(a,b){ return nm[b]-nm[a]||recent(a,b); };
  }
  function listed(){ return S.gage===null?V.sorted:V.sorted.filter(function(j){ return E[j][ek.g]===S.gage; }); }
  function sortAndList(){ V.sorted=V.match.slice().sort(comparator()); renderList(); }
  function renderList(){
    var box=$("eplist"), rows=listed(); box.textContent="";
    if(!rows.length){ box.appendChild(h("div","eprow more","No episode matches these filters. Loosen one of them, or reset.")); return; }
    rows.slice(0,S.limit).forEach(function(j){
      var e=E[j], g=G[e[ek.g]], row=h("div","eprow"+(j===S.ep?" on":"")); row.dataset.j=j; row.tabIndex=0;
      row.appendChild(h("b",null,g[gk.name]));
      var m=h("div","m"), tot=e[ek.links].length/2;
      m.appendChild(h("em",null,span(e[ek.d0],e[ek.d1])));
      m.appendChild(h("span",null,V.nm[j]+(V.nm[j]<tot?" of "+tot:"")+(tot===1?" report":" reports")));
      m.appendChild(lv(e[ek.flow],LEVEL)); m.appendChild(lv(e[ek.upeak],USDM));
      var t=h("span","tag k",LINK[V.best[j]]); t.title="Best link evidence: "+RPack.LINKTXT[V.best[j]]; m.appendChild(t);
      row.appendChild(m); box.appendChild(row);
    });
    if(rows.length>S.limit){
      var more=h("div","eprow more","Showing "+num(S.limit)+" of "+num(rows.length)+". Show more"); more.dataset.more="1"; more.style.cursor="pointer"; more.tabIndex=0;
      box.appendChild(more);
    }
  }
  function listClick(ev){
    var row=ev.target.closest(".eprow"); if(!row) return;
    if(row.dataset.more){ S.limit+=300; renderList(); return; }
    if(row.dataset.j!==undefined) selectEpisode(+row.dataset.j,true);
  }
  $("eplist").addEventListener("click",listClick);
  $("eplist").addEventListener("keydown",function(ev){ if(ev.key==="Enter"){ listClick(ev); } });

  function selectGage(gi){
    S.gage=gi; S.limit=150;
    var bar=$("gagebar"), g=G[gi]; bar.textContent=""; bar.style.display="block";
    var x=h("span","x","show all ×"); x.addEventListener("click",function(){ clearGage(true); });
    bar.appendChild(x); bar.appendChild(document.createTextNode("Episodes at "+g[gk.name]+" (USGS "+g[gk.site]+")"));
    renderList();
    var rows=listed();
    if(rows.length) selectEpisode(rows[0],true);
  }
  function clearGage(redraw){
    S.gage=null; $("gagebar").style.display="none";
    if(redraw) renderList();
  }

  /* ------------------------------------------------------------------ one episode */
  function selectEpisode(j,fit){
    S.ep=j; S.tok++;
    document.querySelectorAll("#eplist .eprow.on").forEach(function(r){ r.classList.remove("on"); });
    var row=document.querySelector('#eplist .eprow[data-j="'+j+'"]'); if(row) row.classList.add("on");
    try{ history.replaceState(null,"","#ep="+epId(j)); }catch(err){}
    renderDetail(j); openDock(j); showOnMap(j,fit); legend($("sel-metric").value);
  }

  function verdict(e,g){
    var v=h("div","verdict"), c=e[ek.cond], p=pp(e[ek.pmin]), u=e[ek.upeak]<0?"no map":USDM_LONG[e[ek.upeak]];
    function say(head,body){ v.appendChild(h("b",null,head)); v.appendChild(document.createTextNode(" "+body)); }
    if(c===1) say("Low flow and drought.","The 7-day flow fell to "+p+" for the time of year, and the basin reached "+u+" on the Drought Monitor.");
    else if(c===2) say("Low flow, no drought on the map.","The 7-day flow fell to "+p+" for the time of year while the Drought Monitor showed "+(e[ek.upeak]===1?"D0 (abnormally dry, not a drought class)":"no dryness")+" over the basin. A filter on drought class alone would miss this episode.");
    else if(c===3) say("Drought on the map, flow not low.","The basin reached "+u+", but the lowest 7-day flow stayed at "+p+"."+(g[gk.reg]>=2?" Flow at this gage is "+REG_LONG[g[gk.reg]].toLowerCase()+": releases can hold the river up.":""));
    else if(c===4) say("Neither low flow nor drought.","Lowest 7-day flow at "+p+", Drought Monitor at "+u+". The report may describe a lake, a short or local event, or an impact carried over from an earlier dry spell.");
    else say("No flow record.",g[gk.flow]===0?"There is no USGS daily flow for this gage in this build of the catalogue.":"The gage has no usable daily flow, or too short a record for percentiles, in the window of this episode.");
    return v;
  }
  function tile(big,small,swatch){
    var d=h("div"), b=h("b"); if(swatch!==undefined) b.appendChild(sw(swatch));
    b.appendChild(document.createTextNode(big)); d.appendChild(b); d.appendChild(h("span",null,small)); return d;
  }
  function renderDetail(j){
    var e=E[j], g=G[e[ek.g]], box=$("detail"), L=e[ek.links], k;
    box.hidden=false; box.textContent="";
    box.appendChild(h("h3",null,g[gk.name]));
    box.appendChild(h("div","per","USGS "+g[gk.site]+" · "+area(g[gk.km2])+" · "+REG_LONG[g[gk.reg]]+(g[gk.reach]?" · NWM reach "+g[gk.reach]:"")));
    box.appendChild(h("div","per","Episode "+epId(j)+" · reports "+span(e[ek.d0],e[ek.d1])+" · data window "+span(e[ek.w0],e[ek.w1])));
    box.appendChild(verdict(e,g));

    var kv=h("div","kv");
    kv.appendChild(tile(e[ek.flow]<0?"n/a":(LEVEL[e[ek.flow]]+" · "+ord(e[ek.pmin])),"Lowest 7-day flow around the reports, percentile for the time of year",e[ek.flow]));
    kv.appendChild(tile(e[ek.p0]===null?"n/a":ord(e[ek.p0]),"Flow percentile on the day of the first report"));
    var q7=e[ek.q7], s2=g[gk.q2], s10=g[gk.q10], has=function(v){ return v!==null&&v!==undefined; };
    kv.appendChild(tile(has(q7)?RChart.fmtQ(q7,"cfs"):"n/a","Lowest 7-day flow around the reports"));
    kv.appendChild(tile(e[ek.r10]===1?"At or below 7Q10":(e[ek.r2]===1?"At or below 7Q2":(e[ek.r2]===0?"Above 7Q2":"n/a")),
      !has(s2)?"7Q2 and 7Q10: fewer than "+M.cfg.flow.nq_min_years+" complete years of daily flow at this gage"
      :"7Q2 "+RChart.fmtQ(s2,"cfs")+" · 7Q10 "+RChart.fmtQ(s10,"cfs")+" at this gage, from "+g[gk.nqy]+" years"+(s2===0?"; a statistic of zero is not tested":(s10===0?"; a 7Q10 of zero is not tested":""))));
    kv.appendChild(tile(e[ek.sdays]+(e[ek.sdays]===1?" day":" days"),e[ek.s0]===null?"below the 20th percentile; no low-flow spell in the window":"below the 20th percentile, spell "+span(e[ek.s0],e[ek.s1])));
    kv.appendChild(tile(e[ek.upeak]<0?"no map":USDM_LONG[e[ek.upeak]],"Worst Drought Monitor level of the basin"+(e[ek.dsci]>=0?" (DSCI "+e[ek.dsci]+" of 500)":""),e[ek.upeak]));
    kv.appendChild(tile(e[ek.u0]<0?"no map":USDM[e[ek.u0]],"Drought Monitor level at the first report",e[ek.u0]));
    kv.appendChild(tile(e[ek.cov]+"%","of the data window has USGS daily flow"));
    box.appendChild(kv);

    var sec=h("div","sec","National Water Model v3.0"); box.appendChild(sec);
    var n=e[ek.nwm], nv=h("div","verdict");
    if(n){
      var kq=(n.length>5&&n[5]!==null&&n[5]!==undefined)?n[5].toFixed(2):"n/a";
      nv.appendChild(h("b",null,"KGE "+(n[2]===null?"n/a":n[2].toFixed(2))+" on low flows, "+kq+" on all flows."));
      nv.title="Kling-Gupta efficiency of the modelled daily flow against USGS over the data window. Low flows: computed on inverse flow, 1/(Q + 1% of the mean observed flow). All flows: computed on the flow itself. 1 is a perfect match.";
      nv.appendChild(document.createTextNode(" Bias "+(n[3]===null?"n/a":(n[3]>0?"+":"")+n[3]+"%")+" over the window ("+num(n[4])+" days). Lowest modelled 7-day flow: "+pp(n[0])+" of the model's own climatology"+(n[1]>=0?", "+LEVEL[n[1]]:"")+"."));
    }else if(e[ek.retro]===0){
      nv.appendChild(h("b",null,"Outside the retrospective."));
      nv.appendChild(document.createTextNode(" The run ends in January 2023; this episode is later. Operational analysis output would be needed."));
    }else if(M.nwm.available){
      nv.appendChild(h("b",null,"No modelled flow for this episode."));
      nv.appendChild(document.createTextNode(" The retrospective is in the catalogue, but the reach of this gage carries no values in it, or the window has no days with modelled flow."));
    }else{
      nv.appendChild(h("b",null,"Awaiting extraction."));
      nv.appendChild(document.createTextNode(" "+e[ek.retro]+"% of the data window is inside the retrospective (February 1979 to January 2023). The modelled flow appears here and on the hydrograph once the extraction in idas/ has been run."));
    }
    box.appendChild(nv);

    var order=[]; for(k=0;k<L.length;k+=2) order.push([L[k],L[k+1],RPack.linkText(e,ek,k/2)]);
    order.sort(function(a,b){ return I[a[0]][ik.day]-I[b[0]][ik.day]; });
    sec=h("div","sec","Reports linked to this basin"); sec.appendChild(h("small",null,order.length+(order.length===1?" report":" reports"))); box.appendChild(sec);
    order.forEach(function(p){ box.appendChild(reportBlock(p[0],p[1],p[2])); });

    var row=h("div","btnrow"), dl=h("button","btn2","Download this episode"), a=h("a","btn2","USGS gage page");
    dl.addEventListener("click",function(){ runDownload("full",[j],dl); });
    a.href="https://waterdata.usgs.gov/monitoring-location/"+encodeURIComponent(g[gk.site])+"/"; a.target="_blank"; a.rel="noopener"; a.style.textAlign="center";
    row.appendChild(dl); row.appendChild(a); box.appendChild(row);
    box.scrollIntoView({block:"nearest",behavior:"smooth"});
  }
  function reportBlock(i,cls,why){
    var r=I[i], d=h("details","rep"), s=h("summary"), m=h("div","m");
    if(!V.ok[i]||!F.link.has(cls)) d.style.opacity="0.6";
    var t=h("span","tag k",LINK[cls]); t.title=why||RPack.LINKTXT[cls]; s.appendChild(t);
    s.appendChild(document.createTextNode(" "+RChart.fmtDay(r[ik.day])+" · "+(r[ik.title]||"Untitled report")));
    R.sectors.forEach(function(x,b){ if(r[ik.sectors]&(1<<b)) m.appendChild(h("span","tag",x[1])); });
    if(r[ik.waters]) m.appendChild(h("span",null,r[ik.waters]));
    if(!V.ok[i]||!F.link.has(cls)) m.appendChild(h("span",null,"outside the current filters"));
    s.appendChild(m); d.appendChild(s);
    var body=h("div","body","Loading the report..."); d.appendChild(body);
    d.addEventListener("toggle",function(){
      if(!d.open||d._done) return; d._done=true;
      loadText(Math.floor(i/100)).then(function(ch){
        var x=ch[i%100]; body.textContent="";
        body.appendChild(h("div",null,x.d||"No description."));
        var types=[]; R.classes.forEach(function(c,b){ if(r[ik.classes]&(1<<b)) types.push(c[1]); });
        var bits=["Report "+r[ik.id], "impact types: "+(types.join(", ")||"none")];
        if(x.q) bits.push("numbers quoted: "+x.q);
        if(x.e!==null&&x.e!==r[ik.day]) bits.push("ends "+RChart.fmtDay(x.e));
        bits.push(r[ik.ncounty]?(r[ik.ncounty]+(r[ik.ncounty]===1?" county":" counties")+" in "+r[ik.states]):("statewide or city report, "+r[ik.states]));
        if(r[ik.usdm]>=0) bits.push("Drought Monitor at the reported area: "+USDM[r[ik.usdm]]);
        body.appendChild(h("div","src",bits.join(" · ")));
        if(x.s) body.appendChild(h("div","src","Source: "+x.s));
      }).catch(function(){ d._done=false; body.textContent="The report text could not be loaded. If you opened this page from disk, serve the folder instead (README.md)."; });
    });
    return d;
  }

  /* basin, reporting counties and cities of the selected episode */
  function showOnMap(j,fit){
    var e=E[j], g=G[e[ek.g]], tok=S.tok, L_=e[ek.links], k;
    selLayer.clearLayers(); placeLayer.clearLayers();
    selLayer.addLayer(L.circleMarker([g[gk.lat],g[gk.lon]],{pane:"ring",radius:11,color:"#f2b705",weight:2.5,fill:false,interactive:false}));
    var dockH=$("maparea").classList.contains("docked")?370:20;
    if($("ly-basin").checked){
      loadBasin(g[gk.site]).then(function(geom){
        if(tok!==S.tok) return;
        var lyr=L.geoJSON(geom,{pane:"basin",interactive:false,style:{color:"#f2b705",weight:2,fillColor:"#f2b705",fillOpacity:0.07}});
        selLayer.addLayer(lyr);
        if(fit){ var b=lyr.getBounds().extend([g[gk.lat],g[gk.lon]]); map.fitBounds(b,{paddingTopLeft:[30,80],paddingBottomRight:[30,dockH],maxZoom:10}); }
      }).catch(function(){ if(fit&&tok===S.tok) map.setView([g[gk.lat],g[gk.lon]],Math.max(map.getZoom(),8)); });
    }else if(fit){ map.setView([g[gk.lat],g[gk.lon]],Math.max(map.getZoom(),8)); }
    if(!$("ly-place").checked) return;
    var chunks={}, ids=[]; for(k=0;k<L_.length;k+=2){ ids.push(L_[k]); chunks[Math.floor(L_[k]/100)]=1; }
    Promise.all(Object.keys(chunks).map(function(c){ return loadText(+c).then(function(a){ return [+c,a]; }); })).then(function(parts){
      if(tok!==S.tok) return;
      var by={}; parts.forEach(function(p){ by[p[0]]=p[1]; });
      var fips={}, cities={};
      ids.forEach(function(i){
        var x=by[Math.floor(i/100)][i%100];
        if(x.c.length<=60) x.c.forEach(function(f){ fips[f]=1; });
        x.p.forEach(function(p){ cities[p[0]+","+p[1]]=p; });
      });
      var feats=Object.keys(fips).map(function(f){ return COUNTY[f]; }).filter(Boolean);
      if(feats.length) selLayer.addLayer(L.geoJSON({type:"FeatureCollection",features:feats},{pane:"cty",interactive:false,
        style:{color:"#b9c2cf",weight:1,dashArray:"4 3",fillColor:"#b9c2cf",fillOpacity:0.09}}));
      Object.keys(cities).forEach(function(key){
        var p=cities[key], m=L.circleMarker([p[0],p[1]],{radius:4,color:"#0b0e13",weight:1,fillColor:"#ffffff",fillOpacity:1});
        m.bindTooltip(function(){ return h("div",null,p[2]+" (named in a report)"); },{direction:"top"});
        placeLayer.addLayer(m);
      });
    }).catch(function(){});
  }

  /* ------------------------------------------------------------------ hydrograph dock */
  function dockLegend(P){
    var box=$("dock-legend"); box.textContent="";
    function item(cls,label,style){ var k=h("span","lk"), i=h("span",cls); if(style) i.style.background=style; k.appendChild(i); k.appendChild(document.createTextNode(label)); box.appendChild(k); }
    item("ln","USGS observed");
    if(P&&P.nwm&&Array.prototype.some.call(P.nwm,function(v){ return !isNaN(v); })) item("ln nwm","NWM v3.0 retrospective"); else box.appendChild(h("span","lk",M.nwm.available?"NWM v3.0: none in this window":"NWM v3.0: awaiting extraction"));
    item("tri","report");
    /* thresholds: buttons that switch each one on and off. The two percentile zones start on, the 7Q2 and 7Q10 off. */
    var grp=h("span","thr"), nq=(S.opt&&S.opt.nq)||{}, yrs=nq.years?" ("+nq.years+" climatic years since "+M.cfg.flow.start.slice(0,4)+")":"";
    grp.appendChild(h("span","lab","Thresholds"));
    function has(v){ return v!==null&&v!==undefined; }
    function toggle(key,label,cls,style,ok,tipOn,tipOff){
      var b=h("button","tg"), i=h("span",cls); b.type="button"; if(style) i.style.background=style;
      b.appendChild(i); b.appendChild(document.createTextNode(label));
      b.disabled=!ok; b.title=ok?tipOn+" Click to show or hide.":tipOff;
      b.setAttribute("aria-pressed",ok&&S.thr[key]?"true":"false");
      b.addEventListener("click",function(){ S.thr[key]=!S.thr[key]; b.setAttribute("aria-pressed",S.thr[key]?"true":"false"); drawDock(); });
      grp.appendChild(b);
    }
    var noPct=P?"No percentile at this gage: the record is too short.":"Loading the daily flow.";
    toggle("p20","20th pct","zone","rgba(252,211,127,0.45)",!!(P&&P.hasThr),"7-day flow below the 20th percentile for the time of year.",noPct);
    toggle("p5","5th pct","zone","rgba(230,0,0,0.55)",!!(P&&P.hasThr),"7-day flow below the 5th percentile for the time of year.",noPct);
    var noNq="Not available at this gage: fewer than "+M.cfg.flow.nq_min_years+" complete years of daily flow.";
    toggle("q2","7Q2","ln q2",null,has(nq.q2),"7Q2: the lowest 7-day mean flow expected once in 2 years, "+RChart.fmtQ(nq.q2,S.unit)+" at this gage"+yrs+".",noNq);
    toggle("q10","7Q10","ln q10",null,has(nq.q10),"7Q10: the lowest 7-day mean flow expected once in 10 years, "+RChart.fmtQ(nq.q10,S.unit)+" at this gage"+yrs+".",noNq);
    box.appendChild(grp);
  }
  function openDock(j){
    var e=E[j], g=G[e[ek.g]], tok=S.tok, body=$("dockbody"), L_=e[ek.links], reports=[], k;
    $("maparea").classList.add("docked");
    var ttl=$("dock-ttl"); ttl.textContent=g[gk.name]+" "; ttl.appendChild(h("small",null,"USGS "+g[gk.site]+" · "+span(e[ek.w0],e[ek.w1])));
    for(k=0;k<L_.length;k+=2) reports.push({day:I[L_[k]][ik.day],title:I[L_[k]][ik.title]});
    S.P=null; S.opt={d0:e[ek.d0],d1:e[ek.d1],reports:reports,label:"Daily streamflow at "+g[gk.name],
                     nq:{q2:g[gk.q2],q10:g[gk.q10],years:g[gk.nqy]}};
    body.textContent=""; body.appendChild(h("div","msg","Loading the daily flow..."));
    dockLegend(null);
    loadGage(g[gk.site]).then(function(gf){
      if(tok!==S.tok) return;
      S.P=RChart.prepare(gf,e[ek.w0],e[ek.w1],M);
      var ref=gf.ref==="basis"?"percentiles against "+M.cfg.flow.basis[0].slice(0,4)+" to "+M.cfg.flow.basis[1].slice(0,4)
             :(gf.ref==="record"?"percentiles against the whole record ("+gf.refYears+" years)":(gf.ref==="short"?"record too short for percentiles":""));
      if(ref) ttl.querySelector("small").textContent+=" · "+ref;
      dockLegend(S.P); drawDock();
    }).catch(function(){
      if(tok!==S.tok) return;
      body.textContent=""; body.appendChild(h("div","msg","The daily flow of this gage could not be loaded. If you opened this page from disk, serve the folder instead: python -m http.server, then open http://localhost:8000/explore.html"));
    });
  }
  function drawDock(){
    if(!S.P||!$("maparea").classList.contains("docked")) return;
    var o=S.opt;
    if(S.view==="table") RChart.table($("dockbody"),S.P,S.unit);
    else RChart.draw($("dockbody"),S.P,{unit:S.unit,d0:o.d0,d1:o.d1,reports:o.reports,label:o.label,show:S.thr,nq:o.nq});
  }
  function segment(id,attr,key){
    $(id).addEventListener("click",function(ev){
      var b=ev.target.closest("button"); if(!b) return;
      S[key]=b.getAttribute(attr);
      Array.prototype.forEach.call(this.children,function(c){ c.classList.toggle("on",c===b); });
      if(key==="unit") dockLegend(S.P);          /* the button tips quote the 7Q2 and 7Q10 in the chosen unit */
      drawDock();
    });
  }
  segment("seg-unit","data-u","unit"); segment("seg-view","data-v","view");
  $("dock-x").addEventListener("click",function(){ $("maparea").classList.remove("docked"); });
  var rz=null;
  window.addEventListener("resize",function(){ clearTimeout(rz); rz=setTimeout(drawDock,120); });

  /* ------------------------------------------------------------------ downloads */
  function describe(){
    var out=[], pick=function(set,labels){ return Array.from(set).sort().map(function(v){ return labels[v]; }).join(", "); };
    out.push("First report: "+F.y0+" to "+F.y1);
    out.push("States (gage): "+(F.states.size?Array.from(F.states).sort().join(", "):"all"));
    out.push("Water body: "+pick(F.tier,RPack.TIER));
    out.push("Sectors: "+(F.sectors?R.sectors.filter(function(s,i){ return F.sectors&(1<<i); }).map(function(s){ return s[1]; }).join(", "):"all"));
    out.push("Impact types: "+(F.classes?R.classes.filter(function(s,i){ return F.classes&(1<<i); }).map(function(s){ return s[1]; }).join(", "):"all"));
    out.push("Confidence: "+pick(F.conf,RPack.CONF));
    out.push("Link evidence: "+pick(F.link,LINK)+"; at least "+F.nrep+" report(s) per episode");
    out.push("Drought Monitor peak: "+(F.usdm.size?pick(F.usdm,USDM):"any"));
    out.push("Flow level: "+(F.flow.size?pick(F.flow,LEVEL):"any"));
    out.push("Flow against the Drought Monitor: "+(F.cond<0?"any":RPack.COND[F.cond]));
    out.push("Lowest 7-day flow against the 7Q2 and 7Q10: "+(F.nq<0?"any":["above the 7Q2","at or below the 7Q2","at or below the 7Q10"][F.nq]));
    out.push("Drainage area: "+(F.size.size?pick(F.size,SIZE.map(function(s){ return s[0]; })):"any"));
    out.push("Regulation: "+(F.reg.size?pick(F.reg,REG_LONG):"any"));
    if(F.retro) out.push("Only windows fully inside the NWM v3.0 retrospective");
    if(F.cov) out.push("Only windows with at least 90 percent USGS daily flow");
    if(S.gage!==null) out.push("Gage picked on the map: USGS "+G[S.gage][gk.site]);
    return out;
  }
  function runDownload(kind,eps,btn){
    var note=$("dl-note"), buttons=[$("dl-pack"),$("dl-tab"),btn].filter(Boolean);
    if(!eps.length){ note.hidden=false; note.textContent="Nothing to download: no episode matches the filters."; return; }
    buttons.forEach(function(b){ b.disabled=true; });
    note.hidden=false; note.textContent="Preparing "+num(eps.length)+(eps.length===1?" episode":" episodes")+"...";
    var filters=eps.length===1&&btn?["Single episode "+epId(eps[0])]:describe();
    RPack.build(kind,{R:R,eps:eps,nm:V.nm,best:V.best,ok:V.ok,filters:filters,loadGage:loadGage,loadText:loadText},function(msg){ note.textContent=msg+"..."; })
    .then(function(res){
      RPack.save(res);
      note.textContent="Saved "+res.name+" ("+(res.blob.size/1e6).toFixed(1)+" MB)."+(res.note?" "+res.note:"");
    }).catch(function(err){
      note.textContent="The package could not be built ("+(err&&err.message?err.message:"error")+"). If you opened this page from disk, serve the folder instead (README.md).";
    }).then(function(){ buttons.forEach(function(b){ b.disabled=false; }); });
  }
  $("dl-pack").addEventListener("click",function(){ runDownload("full",listed()); });
  $("dl-tab").addEventListener("click",function(){ runDownload("tables",listed()); });

  /* ------------------------------------------------------------------ (i) help, splitter */
  var tip=null;
  function showTip(el){
    hideTip(); tip=h("div","tipbox",el.getAttribute("data-tip")); document.body.appendChild(tip);
    tip.style.maxWidth="340px";
    var r=el.getBoundingClientRect(), w=tip.offsetWidth, hh=tip.offsetHeight;
    var x=Math.min(Math.max(8,r.left-20),window.innerWidth-w-8), y=r.bottom+8;
    if(y+hh>window.innerHeight-8) y=Math.max(8,r.top-hh-8);
    tip.style.left=x+"px"; tip.style.top=y+"px";
  }
  function hideTip(){ if(tip){ tip.remove(); tip=null; } }
  document.querySelectorAll(".i[data-tip]").forEach(function(el){
    el.tabIndex=0; el.setAttribute("role","note"); el.setAttribute("aria-label",el.getAttribute("data-tip"));
    el.addEventListener("mouseenter",function(){ showTip(el); });
    el.addEventListener("mouseleave",hideTip);
    el.addEventListener("focus",function(){ showTip(el); });
    el.addEventListener("blur",hideTip);
    el.addEventListener("click",function(ev){ ev.preventDefault(); ev.stopPropagation(); if(tip) hideTip(); else showTip(el); });
  });
  (function(){
    var sp=$("splitter"), wrap=document.querySelector(".wrap"), drag=false;
    sp.addEventListener("pointerdown",function(ev){ drag=true; sp.setPointerCapture(ev.pointerId); ev.preventDefault(); });
    sp.addEventListener("pointermove",function(ev){
      if(!drag) return;
      var w=Math.min(Math.max(ev.clientX,330),Math.max(330,Math.min(780,window.innerWidth-380)));
      wrap.style.gridTemplateColumns=w+"px 6px 1fr"; map.invalidateSize();
    });
    sp.addEventListener("pointerup",function(){ drag=false; map.invalidateSize(); drawDock(); });
  })();

  /* ------------------------------------------------------------------ start */
  buildControls();
  apply();
  /* explore.html#ep=<episode id> opens that episode */
  function fromHash(){
    var m=/[#&]ep=([0-9]+)-([0-9]{8})/.exec(location.hash);
    if(!m||(S.ep!==null&&epId(S.ep)===m[1]+"-"+m[2])) return;
    var want=Math.round((Date.UTC(+m[2].slice(0,4),+m[2].slice(4,6)-1,+m[2].slice(6,8))-EPOCH)/DAY);
    for(var j=0;j<E.length;j++){ if(E[j][ek.d0]===want&&G[E[j][ek.g]][gk.site]===m[1]){ selectEpisode(j,true); break; } }
  }
  window.addEventListener("hashchange",fromHash);
  fromHash();
})();
