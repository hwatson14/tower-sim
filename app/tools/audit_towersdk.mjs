// Cold-source audit only. Never load account exports or execute from the hot path.
// Run with a pinned, lifecycle-script-disabled installation in an isolated CI job.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const PIN='4.0.0';
const SOURCE_COMMIT='68a25a70f4ddbcea38967abff8a549dc5504c499';
const sdkRoot=process.env.TOWERSIM_SDK_ROOT;
if(!sdkRoot || !path.isAbsolute(sdkRoot)) throw Error('explicit absolute SDK installation directory required');
const require=createRequire(path.join(sdkRoot,'package.json'));
const manifest=JSON.parse(fs.readFileSync(path.join(sdkRoot,'node_modules/@beardedunicorn/thetowersdk/package.json'),'utf8'));
if(manifest.version!==PIN) throw Error('SDK version mismatch');
const d=require('@beardedunicorn/thetowersdk/data');
const m=require('@beardedunicorn/thetowersdk/mechanics');
const ROOT=process.cwd();
const DIR=path.join(ROOT,'kb/global-rules/tables');
const indexName='rend-catalog-index-v1.8.4.json';
const index=JSON.parse(fs.readFileSync(path.join(DIR,indexName),'utf8'));
if(index.catalog_version!=='1.8.4'||index.game_version!==2026111400) throw Error('unexpected Rend source version');
const entries=fs.readdirSync(DIR).filter(n=>/^rend-.*-v1\.8\.4\.json$/.test(n)&&n!==indexName)
  .flatMap(n=>{
    const j=JSON.parse(fs.readFileSync(path.join(DIR,n),'utf8'));
    if(j.catalog_version!==index.catalog_version||j.game_version!==index.game_version)throw Error('mixed source versions');
    return j.entries;
  });
const id=(domain,key,track)=>JSON.stringify([domain,key,track]);
const expected=new Set(Object.entries(index.domains).flatMap(([domain,es])=>es.flatMap(e=>e.tracks.map(t=>id(domain,e.key,t)))));
const seen=new Set();
const audit=[],fills=[];
const validNum=x=>typeof x==='number'&&Number.isFinite(x);
const near=(a,b)=>validNum(a)&&validNum(b)&&Math.abs(a-b)<=Math.max(1e-8,1e-8*Math.max(Math.abs(a),Math.abs(b)));
const displayNear=(a,b)=>validNum(a)&&validNum(b)&&Math.abs(a-b)<=Math.max(.005001,1e-5*Math.max(Math.abs(a),Math.abs(b)));
const aliases={'Recovery Package Chance':'Package Chance'};
const enhAliases={'Rend Armor Mult +':'Rend Armor','Super Crit Multi +':'Super Crit Mult','Enemy Level Skips +':'Enemy Level Skip'};
const enhDefinitions=new Map(d.getWorkshopEnhancementDefinitions().map(e=>[e.label,e]));
const moduleCoin=(n)=>{
  if(n===1)return '0';
  if(n<=160)return String(d.getModuleCoinUpgradeCost(n));
  const N=BigInt(n);
  let a;
  if(n<=200)a=(N-161n)*50000000000000n+10000000000000n;
  else if(n<=240)a=((N-200n)*(N-201n)/2n+2n)*1250000000000000n;
  else a=((N-240n)*(N-241n)/2n+2n)*500000000000000000n;
  if(!near(Number(a),d.getModuleCoinUpgradeCost(n)))throw Error('module coin formula disagrees with pinned SDK');
  return a.toString();
};
const costSafe=x=>Number.isSafeInteger(x)&&x>=0?String(x):null;
const isPriceString=x=>typeof x==='string'&&/^\d+$/.test(x);

function candidateFor(domain,key,track,t){
  if(/^workshop(Attack|Defense|Utility)$/.test(domain)){
    // Existing Rend contract uses the raw Workshop table storage units, not
    // the SDK's normalized screen units. No fitted unit transformations.
    const sdkKey=aliases[key]??key;
    const rows=d.WORKSHOP_DATA[sdkKey];
    if(!rows)return {reason:'no SDK key'};
    const cap=Math.max(...Object.keys(rows).map(Number));
    if(cap!==t.maxLevel)return {reason:'cap mismatch',sdkCap:cap};
    const values=[];
    for(let n=0;n<=cap;n++){
      if(!Object.hasOwn(rows,String(n)))return {reason:'SDK row missing',level:n};
      const prev=n>0?rows[String(n-1)]:null;
      values.push({level:n,effectValue:rows[String(n)].value,cost:n===0?'0':costSafe(prev?.coins),comparisonCost:n===0?0:prev?.coins});
    }
    return {source:'SDK WORKSHOP_DATA raw values; prior row coin cost',values};
  }
  if(domain==='workshopPlus'){
    const name=enhAliases[key]??key.replace(/ \+$/,'');
    const def=enhDefinitions.get(name);
    if(!def)return {reason:'no SDK enhancement key'};
    if(def.maxLevel!==t.maxLevel)return {reason:'cap mismatch',sdkCap:def.maxLevel};
    const prices=d.getWorkshopCostsByKey(def.key);
    if(!prices||prices.length!==t.maxLevel)return {reason:'SDK price count mismatch'};
    // Effect candidate from exact retained linear anchors, not asserted as
    // a second SDK effect source. All retained effect rows must match.
    const step=key==='Land Mine Damage +'?.06:.01;
    const values=Array.from({length:t.maxLevel+1},(_,n)=>({level:n,effectValue:1+n*step,cost:n===0?'0':costSafe(prices[n-1]),comparisonCost:n===0?0:prices[n-1]}));
    return {source:'SDK enhancement prior-row price; Rend linear effect model',values};
  }
  if(domain==='moduleSlot'&&(track==='multiplierEfficiency'||track==='substatEfficiency')){
    const prices=track==='multiplierEfficiency'?d.ASSIST_MODULE_MULTIPLIER_STONE_COSTS:d.ASSIST_MODULE_SUBSTAT_STONE_COSTS;
    if(prices.length+1!==t.maxLevel)return {reason:'assist cap mismatch'};
    const values=Array.from({length:t.maxLevel},(_,i)=>{
      const n=i+1;return {level:n,effectValue:n,cost:n===1?'0':costSafe(prices[n-2]),comparisonCost:n===1?0:prices[n-2]};
    });
    return {source:'SDK explicit free 1% unlocked baseline + assist stone prices; unlock cost excluded',values};
  }
  if(domain==='moduleSlot'&&(track==='primary'||track==='assist')){
    if(t.maxLevel!==300)return {reason:'slot cap mismatch'};
    const values=Array.from({length:300},(_,i)=>{
      const n=i+1;
      return {level:n,cost:n===1?'0':costSafe(d.getModuleShardUpgradeCost(n)),secondaryCost:moduleCoin(n),secondaryCurrency:'coins',comparisonCost:n===1?0:d.getModuleShardUpgradeCost(n)};
    });
    return {source:'SDK slot price formula; exact integer coin reconstruction above L160',values};
  }
  if(domain==='module')return {reason:'retired per-copy ladder; slot pricing is authoritative'};
  return {reason:'not in sparse-source audit scope'};
}

function compare(entry,track,t){
  const identity={domain:entry.domain,key:entry.key,track};
  const old=new Map(t.levels.map(r=>[r.level,r]));
  const missing=Array.from({length:t.maxLevel},(_,i)=>i+1).filter(n=>!old.has(n));
  const c=candidateFor(entry.domain,entry.key,track,t);
  const row={...identity,maxLevel:t.maxLevel,missingRows:missing.length,source:c.source??null};
  if(!c.values)return {...row,disposition:c.reason,sdkCap:c.sdkCap??null};
  const proposed=new Map(c.values.map(r=>[r.level,r]));
  const fields=['effectValue','cost','secondaryCost'];
  const stats={};
  for(const field of fields){
    let matches=0,displayMatches=0,mismatches=0,unavailable=0,firstMismatch=null,known=0;
    for(const r of t.levels){
      if(r[field]==null)continue;
      known++;
      const candidate=proposed.get(r.level);
      const value=candidate?.[field];
      if(field==='effectValue'){
        if(!validNum(value)){unavailable++;continue;}
        if(near(value,r[field]))matches++;
        else if(displayNear(value,r[field]))displayMatches++;
        else{mismatches++;firstMismatch??={level:r.level,rend:r[field],sdk:value};}
      }else{
        const comparand=field==='cost'?candidate?.comparisonCost:(value==null?null:Number(value));
        if(value!=null&&isPriceString(String(value))&&isPriceString(String(r[field]))&&BigInt(value)===BigInt(r[field]))matches++;
        else if(comparand!=null&&displayNear(comparand,Number(r[field])))displayMatches++;
        else if(comparand==null)unavailable++;
        else {mismatches++;firstMismatch??={level:r.level,rend:r[field],sdk:value??comparand};}
      }
    }
    // Price acceptance is intentionally strict. A displayed/rounded match
    // is useful comparison evidence, not an exact currency replacement.
    const accepted=known>=2&&matches===known;
    stats[field]={known,matches,displayMatches,mismatches,unavailable,accepted,firstMismatch};
  }
  const newRows=[];
  for(const n of missing){
    const v=proposed.get(n);if(!v)continue;
    const r={level:n};
    if(stats.effectValue.accepted&&validNum(v.effectValue))r.effectValue=v.effectValue;
    if(stats.cost.accepted&&v.cost!==null&&v.cost!==undefined)r.cost=v.cost;
    if(stats.secondaryCost.accepted&&v.secondaryCost!=null){r.secondaryCost=v.secondaryCost;r.secondaryCurrency=v.secondaryCurrency;}
    // Require at least one actual numeric field. Partial rows stay partial.
    if(Object.keys(r).length>1)newRows.push(r);
  }
  const allRequired=fields.filter(k=>stats[k].known>0);
  const completeRows=newRows.filter(r=>allRequired.every(k=>r[k]!=null)).length;
  if(newRows.length)fills.push({...identity,source:c.source,fields:Object.fromEntries(fields.map(k=>[k,stats[k].accepted])),rows:newRows});
  return {...row,stats,newRows:newRows.length,completeRows,disposition:newRows.length?'conditional gap fill':'no admitted gap fields'};
}

for(const e of entries)for(const [track,t] of Object.entries(e.tracks)){
  const k=id(e.domain,e.key,track);
  if(seen.has(k)||!expected.has(k))throw Error('Rend index mismatch '+k);
  seen.add(k);
  if(['workshopAttack','workshopDefense','workshopUtility','workshopPlus','moduleSlot','module'].includes(e.domain))audit.push(compare(e,track,t));
}
if(seen.size!==639||expected.size!==seen.size)throw Error('incomplete inventory');
const sparse=audit.filter(r=>r.missingRows>0);
if(sparse.length!==75)throw Error('unexpected sparse scope '+sparse.length);

function readCsv(name){
  const lines=fs.readFileSync(path.join(ROOT,'kb/enemies/tables',name),'utf8').trim().split(/\r?\n/).map(x=>x.split(','));
  return {columns:lines[0].slice(1),rows:lines.slice(1)};
}
const health=readCsv('enemy-health-table.csv'),attack=readCsv('enemy-damage-table.csv');
const tiers=health.columns;
const enemy=[];
for(let i=0;i<tiers.length;i++){
  const name=tiers[i];
  const campaign=/^Tier (\d+)$/.exec(name);
  const tier=campaign?Number(campaign[1]):d.TOURNAMENT_LEAGUE_TIER_BASES[name];
  if(!Number.isInteger(tier)){enemy.push({name,error:'no league mapping'});continue;}
  const stats={health:[],attack:[]};
  for(const [stat,table] of [['health',health],['attack',attack]]){
    for(const row of table.rows){
      const w=Number(row[0]),actual=Number(row[i+1]);
      if(!(actual>0)||!Number.isFinite(actual))continue;
      // Legacy reference values often show the unfloored health curve.
      const opts={tier,wave:w,tournament:!campaign,isTestingTournamentConditions:false};
      const candidate=stat==='health'?m.computeWaveBaseHealthRaw(opts):m.computeWaveBaseDamage(opts);
      if(!validNum(candidate)||candidate<=0)continue;
      stats[stat].push({wave:w,ratio:candidate/actual});
    }
  }
  const summarize=rows=>{
    const a=rows.map(r=>Math.abs(r.ratio-1)).sort((a,b)=>a-b);
    return {compared:a.length,within1pct:a.filter(x=>x<=.01).length,within5pct:a.filter(x=>x<=.05).length,
      medianRelative:a.length?a[Math.floor(a.length/2)]:null,p95Relative:a.length?a[Math.floor(.95*(a.length-1))]:null,
      worstRelative:a.length?a.at(-1):null,
      first:rows[0]??null,last:rows.at(-1)??null};
  };
  enemy.push({name,tier,health:summarize(stats.health),attack:summarize(stats.attack)});
}
const profile={schema_version:1,sdk_version:PIN,source_commit:SOURCE_COMMIT,max_wave:100000,
  tier_pressure:m.CAMPAIGN_TIER_PRESSURE,damage_attenuation:m.DAMAGE_TIER_ATTENUATION,
  health:m.REGRESSION_HP_PROFILE,damage:m.REGRESSION_DAMAGE_PROFILE,league_tiers:d.TOURNAMENT_LEAGUE_TIER_BASES};
if(profile.tier_pressure.length!==25||profile.damage_attenuation.length!==25)throw Error('SDK profile tier coverage changed');
console.log('SDK_WAVE_PROFILE '+JSON.stringify(profile));
const waveFixtures=[];
for(let tier=1;tier<=24;tier++)for(const wave of [1,2,5,9,10,19,20,29,30,59,60,99,100,101,139,182,241,332,499,500,999,1000,1023,1024,2500,5000,10000,30000,100000]){
  for(const context of ['campaign','league','testing']){
    const input={tier,wave,tournament:context!=='campaign',isTestingTournamentConditions:context==='testing'};
    const hp=m.computeWaveBaseHealthRaw(input),attack=m.computeWaveBaseDamage(input);
    waveFixtures.push({tier,wave,context,hp:Number.isFinite(hp)?hp:null,attack:Number.isFinite(attack)?attack:null});
  }
}
const tournamentContexts=[];
for(const name of tiers.filter(n=>!/^Tier /.test(n))){
  const tier=d.TOURNAMENT_LEAGUE_TIER_BASES[name];if(!tier)continue;
  const j=tiers.indexOf(name);
  for(const context of ['league','testing']){
    const stats={health:[],attack:[]};
    for(const [stat,table] of [['health',health],['attack',attack]])for(const row of table.rows){
      const wave=Number(row[0]),actual=Number(row[j+1]);
      if(!Number.isFinite(actual)||actual<=0)continue;
      const opts={tier,wave,tournament:true,isTestingTournamentConditions:context==='testing'};
      const value=stat==='health'?m.computeWaveBaseHealthRaw(opts):m.computeWaveBaseDamage(opts);
      if(Number.isFinite(value)&&value>0)stats[stat].push(Math.abs(value/actual-1));
    }
    tournamentContexts.push({name,context,health:stats.health.length,attack:stats.attack.length,
      healthWithin5:stats.health.filter(x=>x<=.05).length,attackWithin5:stats.attack.filter(x=>x<=.05).length,
      medianHealth:stats.health.sort((a,b)=>a-b)[Math.floor(stats.health.length/2)],
      medianAttack:stats.attack.sort((a,b)=>a-b)[Math.floor(stats.attack.length/2)]});
  }
}
console.log('SDK_TOURNAMENT_CONTEXTS '+JSON.stringify(tournamentContexts));
const newTierProbes=[22,23,24].map(tier=>({tier,wave:1000,hp:m.computeWaveBaseHealthRaw({tier,wave:1000,tournament:false}),attack:m.computeWaveBaseDamage({tier,wave:1000,tournament:false})}));
const mythicTier=d.TOURNAMENT_LEAGUE_TIER_BASES.Mythic;
const mythic={tier:mythicTier,wave:500,hp:m.computeWaveBaseHealthRaw({tier:mythicTier,wave:500,tournament:true,isTestingTournamentConditions:false}),attack:m.computeWaveBaseDamage({tier:mythicTier,wave:500,tournament:true,isTestingTournamentConditions:false})};
const out=path.resolve(process.argv[2]??'sdk-audit-output');fs.mkdirSync(out,{recursive:true});
const report={schema_version:1,sdk:{package:manifest.name,version:PIN,sourceCommit:SOURCE_COMMIT},rend:{version:index.catalog_version,gameVersion:index.game_version},audit,sparse,enemy,newTierProbes,mythic,
  caveats:['Version compatibility not assumed. Overlap checks are against retained Rend and historical tables, not independent gameplay certification.','Workshop raw units retained. SDK normalized screen units may differ.','Costs above safe integer withheld unless reconstructed from explicit source formula.','Module-copy prices are retired, not runtime slot costs.','Enemy comparisons use specified campaign or tournament context; old tournament data may describe another game version.']};
const overlay={schema_version:1,source:report.sdk,rend:report.rend,entries:fills};
fs.writeFileSync(path.join(out,'sdk-audit.json'),JSON.stringify(report,null,2)+'\n');
fs.writeFileSync(path.join(out,'sdk-overlay.json'),JSON.stringify(overlay,null,2)+'\n');
fs.writeFileSync(path.join(out,'sdk-wave-profile.json'),JSON.stringify(profile,null,2)+'\n');
fs.writeFileSync(path.join(out,'sdk-wave-fixtures.json'),JSON.stringify(waveFixtures)+'\n');
const sum=(a,k)=>a.reduce((n,r)=>n+(r[k]??0),0);
console.log('SDK_AUDIT_SUMMARY '+JSON.stringify({version:PIN,tracksCompared:audit.length,sparse:sparse.length,missingRows:sum(sparse,'missingRows'),
  conditionalFillRows:sum(sparse,'newRows'),completeFillRows:sum(sparse,'completeRows'),fullyClosed:sparse.filter(x=>x.completeRows===x.missingRows).length,
  retiredCopies:sparse.filter(x=>x.domain==='module').length,enemy,newTierProbes,mythic}));
for(const r of sparse)console.log('SDK_TRACK '+JSON.stringify({...r,stats:r.stats&&Object.fromEntries(Object.entries(r.stats).filter(([k,v])=>v.known>0))}));
