/* RIFFLE data package: the tables of the current selection and, on request, the daily flow of every selected
   basin, zipped in the browser. Nothing is sent anywhere; the flow comes from the gage files of this site.

   RPack.build(kind, ctx, progress) -> Promise of {blob, name, note}
     kind   "tables"  catalogue tables only
            "full"    tables plus one daily time-series csv per gage (first RPack.CAP gages of the selection)
     ctx    {R, eps, nm, best, ok, filters, loadGage, loadText}
            eps   episode row numbers, in the order shown;  nm, best   matching reports and best link class per episode
            ok    one flag per report: it passes the report filters;  filters   lines describing the selection */
"use strict";
var RPack=(function(){
  var CAP=500;
  var LINK=["A","B","C","D","E","F"];
  var LINKTXT=["named water body, gage inside the reported area","named water body, gage near the reported area",
               "named water body, statewide report","no water body named, local report, gage inside the area",
               "no water body named, regional report, basin inside the area",
               "the report names a water body with no gage on it or below it; the gage is a proxy in the same area"];
  /* classes A, B and C when the report names a lake or reservoir and the gage is the first one below it */
  var LAKETXT=["named lake or reservoir, first gage below it, inside the reported area",
               "named lake or reservoir, first gage below it, near the reported area",
               "named lake or reservoir, first gage below it, statewide report"];
  /* evidence of link number n of episode row e (ek: field index of the episodes table) */
  function linkText(e,ek,n){
    var cls=e[ek.links][2*n+1], K=ek.lake===undefined?null:e[ek.lake];
    return K&&cls<3&&K.indexOf(n)>=0 ? LAKETXT[cls] : LINKTXT[cls];
  }
  var LEVEL=["not low","F0","F1","F2","F3","F4"], USDM=["not dry","D0","D1","D2","D3","D4"];   /* never the text None: pandas reads it as missing */
  var COND=["no flow record","low flow and drought","low flow, no drought","drought, flow not low","neither"];
  var REG=["reference","minimal regulation evidence","moderately influenced","regulated"];
  var TIER=["","river and streamflow","lake and reservoir","groundwater"], CONF=["high","medium","low"];
  var FLOWREC=["none","yes","short record"];
  var YESNO={"1":"yes","0":"no"};                  /* reached_7q2, reached_7q10: -1 (not testable) gives an empty cell */
  var EPOCH=Date.UTC(2000,0,1), DAY=864e5;

  function iso(d){ return (d===null||d===undefined)?"":new Date(EPOCH+d*DAY).toISOString().slice(0,10); }
  function lab(arr,v){ return (v===null||v===undefined||v<0)?"":arr[v]; }
  function cell(v){
    if(v===null||v===undefined) return "";
    var s=String(v);
    if(typeof v==="string"&&/^[=+@\t]/.test(s)) s=" "+s;          /* a report title must never run as a spreadsheet formula */
    return /[",\r\n]/.test(s)?'"'+s.replace(/"/g,'""')+'"':s;
  }
  function csv(head,rows){ return [head].concat(rows).map(function(r){ return r.map(cell).join(","); }).join("\r\n")+"\r\n"; }
  function bits(mask,table){ var out=[]; table.forEach(function(t,i){ if(mask&(1<<i)) out.push(t[0]); }); return out.join(";"); }
  function fx(t){ var o={}; t.fields.forEach(function(f,i){ o[f]=i; }); return o; }
  function epId(site,d0){ return site+"-"+iso(d0).replace(/-/g,""); }

  /* run fn over items, n at a time */
  function pool(items,n,fn){
    var i=0, out=new Array(items.length);
    function next(){
      if(i>=items.length) return Promise.resolve();
      var k=i++;
      return Promise.resolve(fn(items[k],k)).then(function(v){ out[k]=v; return next(); });
    }
    var runners=[]; for(var r=0;r<Math.min(n,items.length);r++) runners.push(next());
    return Promise.all(runners).then(function(){ return out; });
  }

  function build(kind,c,progress){
    progress=progress||function(){};
    var R=c.R, M=R.meta, G=R.gages.rows, I=R.impacts.rows, E=R.episodes.rows;
    var gk=fx(R.gages), ik=fx(R.impacts), ek=fx(R.episodes);
    var stamp=new Date().toISOString().slice(0,10).replace(/-/g,"");
    var root="RIFFLE_v"+M.version+"_"+stamp+"/";
    var zip=new JSZip();

    /* gages and reports of the selection, in order of first appearance */
    var gageOrder=[], gageSeen={}, impOrder=[], impSeen={};
    c.eps.forEach(function(j){
      var e=E[j], g=e[ek.g], L=e[ek.links];
      if(!(g in gageSeen)){ gageSeen[g]={n:0,wins:[]}; gageOrder.push(g); }
      gageSeen[g].n++; gageSeen[g].wins.push([e[ek.w0],e[ek.w1]]);
      for(var k=0;k<L.length;k+=2){ if(!(L[k] in impSeen)){ impSeen[L[k]]=1; impOrder.push(L[k]); } }
    });
    impOrder.sort(function(a,b){ return a-b; });
    var withSeries= kind==="full" ? gageOrder.slice(0,CAP) : [];
    var seriesSet={}; withSeries.forEach(function(g){ seriesSet[g]=1; });

    /* Level 3: episodes */
    var erows=c.eps.map(function(j){
      var e=E[j], g=G[e[ek.g]], L=e[ek.links], ids=[], cls=[], n=e[ek.nwm];
      for(var k=0;k<L.length;k+=2){ ids.push(I[L[k]][ik.id]); cls.push(LINK[L[k+1]]); }
      return [epId(g[gk.site],e[ek.d0]), g[gk.site], g[gk.name], g[gk.state], g[gk.lat], g[gk.lon], g[gk.km2], lab(REG,g[gk.reg]), g[gk.reach],
              iso(e[ek.d0]), iso(e[ek.d1]), L.length/2, c.nm[j], lab(LINK,c.best[j]), iso(e[ek.w0]), iso(e[ek.w1]),
              iso(e[ek.s0]), iso(e[ek.s1]), e[ek.sdays], e[ek.p0], e[ek.pmin], lab(LEVEL,e[ek.flow]),
              e[ek.q7], g[gk.q2], g[gk.q10], YESNO[e[ek.r2]]||"", YESNO[e[ek.r10]]||"",
              lab(USDM,e[ek.u0]), lab(USDM,e[ek.upeak]), e[ek.dsci]<0?"":e[ek.dsci], COND[e[ek.cond]], e[ek.cov], e[ek.retro],
              n?n[0]:"", n?lab(LEVEL,n[1]):"", (n&&n.length>5)?n[5]:"", n?n[2]:"", n?n[3]:"", ids.join(";"), cls.join(";")];
    });
    zip.file(root+"episodes.csv",csv(["episode_id","site_no","station_name","state","lat","lon","drainage_km2","regulation","nwm_feature_id",
      "first_report","last_report","n_reports","n_reports_matching_filters","best_link_class","window_start","window_end",
      "lowflow_spell_start","lowflow_spell_end","days_below_p20","pct7_at_first_report","pct7_min","flow_level",
      "q7_min_cfs","q7q2_cfs","q7q10_cfs","reached_7q2","reached_7q10",
      "usdm_at_first_report","usdm_peak","dsci_peak","condition","usgs_coverage_pct","nwm_retro_coverage_pct",
      "nwm_pct7_min","nwm_flow_level","nwm_kge","nwm_kge_inverse_flow","nwm_bias_pct","impact_ids","link_classes"],erows));

    /* Level 2: links */
    var lrows=[];
    c.eps.forEach(function(j){
      var e=E[j], g=G[e[ek.g]], L=e[ek.links], id=epId(g[gk.site],e[ek.d0]);
      for(var k=0;k<L.length;k+=2){
        var r=I[L[k]];
        lrows.push([id,g[gk.site],r[ik.id],iso(r[ik.day]),LINK[L[k+1]],linkText(e,ek,k/2),c.ok[L[k]]?"yes":"no"]);
      }
    });
    zip.file(root+"links.csv",csv(["episode_id","site_no","impact_id","report_date","link_class","link_evidence","report_matches_filters"],lrows));

    /* gages */
    zip.file(root+"gages.csv",csv(["site_no","station_name","state","lat","lon","drainage_km2","regulation","record_years","nwm_feature_id","huc8",
      "usgs_daily_record","q7q2_cfs","q7q10_cfs","nq_years","nwm_retro_extracted","n_episodes_selected","timeseries_in_package"],
      gageOrder.map(function(gi){ var g=G[gi];
        return [g[gk.site],g[gk.name],g[gk.state],g[gk.lat],g[gk.lon],g[gk.km2],lab(REG,g[gk.reg]),g[gk.years],g[gk.reach],g[gk.huc8],
                FLOWREC[g[gk.flow]],g[gk.q2],g[gk.q10],g[gk.nqy],g[gk.nwm]?"yes":"no",gageSeen[gi].n,seriesSet[gi]?"yes":"no"]; })));

    /* Level 1: reports, with their text */
    var chunks={}; impOrder.forEach(function(i){ chunks[Math.floor(i/100)]=1; });
    var chunkList=Object.keys(chunks).map(Number), text={};
    progress("Reading the text of "+impOrder.length.toLocaleString("en-US")+" reports");
    return pool(chunkList,6,function(ci){ return c.loadText(ci).then(function(a){ text[ci]=a; }).catch(function(){ text[ci]=null; }); })
    .then(function(){
      zip.file(root+"reports.csv",csv(["impact_id","start_date","end_date","end_date_known","water_body_type","confidence","sectors","impact_types",
        "states","n_counties","usdm_at_report","title","water_bodies","quoted_numbers","description","sources","county_fips","cities"],
        impOrder.map(function(i){
          var r=I[i], ch=text[Math.floor(i/100)], t=ch?ch[i%100]:null;
          return [r[ik.id],iso(r[ik.day]),t?iso(t.e):"",t?t.k:"",TIER[r[ik.tier]],CONF[r[ik.conf]],bits(r[ik.sectors],R.sectors),bits(r[ik.classes],R.classes),
                  r[ik.states],r[ik.ncounty],lab(USDM,r[ik.usdm]),r[ik.title],r[ik.waters],t?t.q:"",t?t.d:"",t?t.s:"",
                  t?t.c.join(";"):"",t?t.p.map(function(p){ return p[2]; }).join(";"):""];
        })));
      zip.file(root+"selection.json",JSON.stringify({catalogue:M.name+" "+M.version,built:M.built,downloaded:new Date().toISOString(),
        filters:c.filters,n_episodes:c.eps.length,n_gages:gageOrder.length,n_reports:impOrder.length},null,1));
      return fetch("assets/templates/riffle_get_data.py").then(function(r){ return r.ok?r.text():null; }).catch(function(){ return null; });
    })
    .then(function(py){
      if(py) zip.file(root+"riffle_get_data.py",py);
      if(!withSeries.length) return 0;
      /* daily flow, one file per gage: the windows of the selected episodes, merged */
      var done=0, failed=0;
      return pool(withSeries,8,function(gi){
        var site=G[gi][gk.site];
        return c.loadGage(site).then(function(gf){
          var wins=gageSeen[gi].wins.slice().sort(function(a,b){ return a[0]-b[0]; }), merged=[wins[0].slice()];
          wins.slice(1).forEach(function(w){ var m=merged[merged.length-1]; if(w[0]<=m[1]+1) m[1]=Math.max(m[1],w[1]); else merged.push(w.slice()); });
          var rows=[];
          merged.forEach(function(w){ rows=rows.concat(RChart.rows(RChart.prepare(gf,w[0],w[1],M),"cfs")); });
          zip.file(root+"timeseries/"+site+".csv",csv(RChart.header("cfs"),rows));
        }).catch(function(){ failed++; }).then(function(){
          done++; if(done%20===0||done===withSeries.length) progress("Daily flow: "+done+" of "+withSeries.length+" gages");
        });
      }).then(function(){ return failed; });
    })
    .then(function(failed){
      zip.file(root+"README.txt",readme(M,c,kind,gageOrder.length,withSeries.length,impOrder.length,failed));
      progress("Compressing");
      return zip.generateAsync({type:"blob",compression:"DEFLATE",compressionOptions:{level:6}});
    })
    .then(function(blob){
      var note=null;
      if(kind==="full"&&gageOrder.length>CAP) note="The selection has "+gageOrder.length.toLocaleString("en-US")+" gages. The package carries daily flow for the first "+CAP+
        " in the order shown; gages.csv says which. Narrow the filters, or run riffle_get_data.py from the package to fetch the rest from USGS and AWS.";
      return {blob:blob,name:"RIFFLE_"+(kind==="full"?"data":"tables")+"_"+stamp+".zip",note:note};
    });
  }

  function readme(M,c,kind,nG,nS,nI,failed){
    var L=[];
    L.push(M.name+" - "+M.long_name);
    L.push("Catalogue version "+M.version+", built "+M.built+". Package made "+new Date().toISOString().slice(0,10)+".");
    L.push("");
    L.push("SELECTION");
    c.filters.forEach(function(f){ L.push("  "+f); });
    L.push("  -> "+c.eps.length+" episodes, "+nG+" gaged basins, "+nI+" reports");
    L.push("");
    L.push("FILES");
    L.push("  episodes.csv    Level 3. One row per basin episode: a gage and a cluster of linked reports (gap of "+M.cfg.episode.gap_days+" days or less).");
    L.push("                  episode_id is <USGS site>-<date of the first report>.");
    L.push("                  q7_min_cfs is the lowest 7-day mean flow between 30 days before the first report and the last report;");
    L.push("                  reached_7q2 and reached_7q10 say whether it is at or below the 7Q2 and the 7Q10 of the gage (empty: not testable).");
    L.push("                  nwm_kge and nwm_kge_inverse_flow are the Kling-Gupta efficiency of the NWM v3.0 daily flow against USGS over");
    L.push("                  the data window: on the flow itself, and on inverse flow, 1/(Q + 1% of the mean observed flow), which weighs the low flows.");
    L.push("  links.csv       Level 2. One row per report and gage, with the class of evidence behind the link (A strongest, F weakest).");
    L.push("  reports.csv     Level 1. The impact reports, with their text, sectors, impact types, counties and cities.");
    L.push("  gages.csv       The gages of the selection, with their 7Q2 and 7Q10 (q7q2_cfs, q7q10_cfs) and the climatic years behind them (nq_years).");
    L.push("  selection.json  The filters, machine readable.");
    if(kind==="full"){
      L.push("  timeseries/<site>.csv   Daily flow at "+nS+" gages, for the data windows of the selected episodes"+(failed?" ("+failed+" could not be read)":"")+".");
      L.push("                  usgs_cfs            USGS daily mean discharge, cubic feet per second (multiply by 0.0283168 for cubic metres per second)");
      L.push("                  usgs_7day_cfs       mean of that day and the six before it");
      L.push("                  flow_level          class of the 7-day flow for the time of year: F0 at or below the 30th percentile, F1 20th, F2 10th, F3 5th, F4 2nd");
      L.push("                  p20_7day_cfs, p05_7day_cfs   20th and 5th percentile of the 7-day flow for that day of the year");
      L.push("                  usdm_basin          weekly U.S. Drought Monitor level of the basin (highest class covering at least half of it with all worse classes)");
      L.push("                  nwm_v3_retro_cfs    National Water Model v3.0 retrospective, daily mean at the reach of the gage"+(M.nwm.available?"":" (not extracted in this build: empty)"));
    }
    L.push("  riffle_get_data.py   Fetches USGS daily flow and the NWM v3.0 retrospective for every row of episodes.csv from the public");
    L.push("                  services (USGS NWIS, NOAA bucket on AWS). Use it for selections larger than the browser package carries.");
    L.push("");
    L.push("DEFINITIONS");
    L.push("  Data window     from "+M.cfg.episode.lead_days+" days before the first report (or 30 days before the low-flow spell began) to "+M.cfg.episode.tail_days+" days after the last report.");
    L.push("  Percentiles     7-day mean flow against the same days of the year (plus and minus "+M.cfg.flow.doy_window+" days), reference "+M.cfg.flow.basis[0].slice(0,4)+" to "+M.cfg.flow.basis[1].slice(0,4)+".");
    L.push("  Low-flow spell  days with the 7-day flow below the "+M.cfg.flow.spell_threshold_pct+"th percentile, gaps of "+M.cfg.flow.spell_pool_days+" days or less pooled.");
    L.push("  Condition       low flow = 7-day flow at or below the 20th percentile around the reports; drought = basin at D1 or worse.");
    L.push("  7Q2, 7Q10       lowest 7-day mean flow expected once in 2 and once in 10 years: one value per gage, for the whole year. From the annual");
    L.push("                  minimum 7-day flows of the climatic years (1 April to 31 March) since "+M.cfg.flow.start.slice(0,4)+", log-Pearson Type III, at least "+M.cfg.flow.nq_min_years+" complete years.");
    L.push("                  Computed by RIFFLE from that record; not the published USGS values. A statistic of zero is not tested.");
    L.push("  NWM v3.0        retrospective run, "+M.nwm.retro_start+" to "+M.nwm.retro_end+". nwm_retro_coverage_pct is the share of the data window inside it.");
    L.push("");
    L.push("READ THIS BEFORE USING THE LINKS");
    L.push("  A link says that a report can be read at a gage. It does not say that the flow at that gage caused the impact.");
    L.push("  Reports follow the news: quiet basins and quiet sectors are under-reported, and a report date can trail the low flow by weeks.");
    L.push("  Class D, E and F links rest on geography alone. In class F the report names a water body the gage is not on.");
    L.push("  A report that names a lake or reservoir is read at the first gage below it (link_evidence says so). That gage records");
    L.push("  what the dam releases, not the level of the lake: check the regulation column before comparing it with a model.");
    L.push("");
    L.push("SOURCES");
    L.push("  Impact reports      National Drought Mitigation Center, Drought Impact Reporter (droughtreporter.unl.edu)");
    L.push("  Drought levels      U.S. Drought Monitor, county statistics (droughtmonitor.unl.edu)");
    L.push("  Observed flow       U.S. Geological Survey, National Water Information System, daily values (parameter 00060)");
    L.push("  Modelled flow       NOAA National Water Model v3.0 retrospective ("+M.nwm.zarr+")");
    L.push("  Basins and gages    USGS gages assimilated by the National Water Model v3.0 ("+M.n_gages_all+" basins)");
    L.push("");
    return L.join("\r\n");
  }

  function save(res){
    var a=document.createElement("a");
    a.href=URL.createObjectURL(res.blob); a.download=res.name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function(){ URL.revokeObjectURL(a.href); },4000);
  }

  return {build:build,save:save,epId:epId,iso:iso,CAP:CAP,LINK:LINK,LINKTXT:LINKTXT,LAKETXT:LAKETXT,linkText:linkText,LEVEL:LEVEL,USDM:USDM,COND:COND,REG:REG,TIER:TIER,CONF:CONF};
})();
