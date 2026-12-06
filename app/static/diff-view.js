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
    if(!file)return '选择文件后，可在生成修复方案后查看对比。';
    if(file.binary)return '此文件为资源文件，不支持代码修复对比。';
    if(placeholder)return '测试源码尚未填充，填充并重新载入后可检测。';
    if(job.status && !samePlan)return 'SDK 版本已改变，当前保留的是上次检测结果，请重新检测。';
    const inJob=job.paths?.includes(path);
    if(inJob && ['queued','running'].includes(job.status))return '正在检测并生成修复方案，请稍候…';
    if(result?.status==='failed' || (inJob && ['failed','interrupted'].includes(job.status)))return '当前文件检测未完成，请查看错误详情并重试；不能据此认定无需适配。';
    if(result?.status==='no_changes')return '当前代码不涉及不兼容变更，无需适配';
    if(file.diff) {
      if(!file.diff.some(row=>row.kind!=='context') && file.proposal?.original!==file.proposal?.modified)return '方案仅包含换行格式变化，没有行级增删。';
      return '';
    }
    if(result?.status==='candidate')return '仅完成名称匹配候选检测，尚未生成修复方案，不能据此认定无需适配。';
    return '检测并生成修复方案后可查看对比。';
  }
  return {build,locate,message};
})();
if(typeof module!=='undefined' && module.exports)module.exports=DiffView;
