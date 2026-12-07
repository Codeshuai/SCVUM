'use strict';
// Shared, DOM-independent review model; no editor library or build step needed.
const DiffView = (() => {
  function build(rows) {
    const unified=[], split=[], changes=[];
    let added=0, removed=0;
    for(let i=0;i<rows.length;) {
      const row=rows[i];
      if(row.kind==='context') {
        unified.push({...row,change:null});
        split.push({left:row,right:row,change:null});
        i++;continue;
      }
      const change=changes.length, start=unified.length, splitStart=split.length;
      const deleted=[], inserted=[];
      while(i<rows.length && rows[i].kind!=='context') {
        const next={...rows[i++],change};unified.push(next);
        (next.kind==='delete'?deleted:inserted).push(next);
      }
      added+=inserted.length;removed+=deleted.length;
      for(let n=0;n<Math.max(deleted.length,inserted.length);n++) {
        split.push({left:deleted[n]||null,right:inserted[n]||null,change});
      }
      changes.push({start,end:unified.length-1,splitStart,splitEnd:split.length-1});
    }
    return {unified,split,changes,added,removed};
  }
  function locate(model, line) {
    const index=model.unified.findIndex(row=>row.old===line);
    if(index<0)return {index:-1,change:-1};
    const exact=model.unified[index].change;
    if(exact!==null)return {index,change:exact};
    // Findings point to original call sites, which may be next to (not inside)
    // a change. Select the closest block while still revealing the call site.
    let change=-1,distance=Infinity;
    model.changes.forEach((block,i)=>{
      const gap=Math.min(Math.abs(index-block.start),Math.abs(index-block.end));
      if(gap<distance){distance=gap;change=i;}
    });
    return {index,change};
  }
  function message({file,result,job={},path,samePlan=true,placeholder=false}) {
    if(!file)return 'Select a file to inspect side-by-side diffs once an adaptation patch is generated.';
    if(file.binary)return 'Binary resource file; code diff comparison is not applicable.';
    if(placeholder)return 'Test source template is currently empty; populate and reload it before running detection.';
    if(job.status && !samePlan)return 'SDK version range has changed; showing cached results from the previous run. Please re-run detection.';
    const inJob=job.paths?.includes(path);
    if(inJob && ['queued','running'].includes(job.status))return 'Detecting affected API usages and generating patch proposals, please wait...';
    if(result?.status==='failed' || (inJob && ['failed','interrupted'].includes(job.status)))return 'Detection did not complete for this file. Check error details and retry; compatibility cannot be assumed.';
    if(result?.status==='no_changes')return 'No incompatible API usages detected; no adaptation required.';
    if(file.diff) {
      if(!file.diff.some(row=>row.kind!=='context') && file.proposal?.original!==file.proposal?.modified)return 'Proposal differs only in line endings with no line-level additions or deletions.';
      return '';
    }
    if(result?.status==='candidate')return 'Only syntactic candidate matching has completed; no semantic verification or patch proposal yet.';
    return 'Run detection and patch generation to view diffs.';
  }
  return {build,locate,message};
})();
if(typeof module!=='undefined' && module.exports)module.exports=DiffView;
