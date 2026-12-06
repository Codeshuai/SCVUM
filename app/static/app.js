'use strict';
const $ = id => document.getElementById(id);
const state = {config:null, cases:[], projects:[], project:null, path:null, file:null, view:'source', plan:null, importing:false, poll:null, fileRequest:0, visibleLines:600, diff:null, change:-1, revealLine:null, split:false, editing:false, editBaseline:'', saving:false, dismissedProposal:null, modelSource:'system', userModel:null};
const statusNames = {candidate:'待确认候选', detected:'已检测使用', pending:'待审阅', accepted:'已接受', rejected:'已拒绝', unchanged:'无需适配', no_changes:'无需适配', edited:'已修改', test_failed:'测试验证未通过'};
const MODEL_OPTIONS = {deepseek:['deepseek-v4-flash','deepseek-v4-pro'],glm:['glm-5.2','glm-5.3'],kimi:['kimi-k3','kimi-k2.7-code']};
const NO_ADAPTATION_MESSAGE = '当前代码不涉及不兼容变更，无需适配';
const busy = () => state.importing || ['queued','running'].includes(state.project?.job?.status);
const activeJob = () => ['queued','running'].includes(state.project?.job?.status);
const fileCompleted = (path=state.path) => !!path && Object.prototype.hasOwnProperty.call(state.project?.file_results||{},path);
const fileOperationBlocked = (path=state.path) => state.importing || (activeJob() && !fileCompleted(path));
const targetSystem = () => $('target-system').value;
const modelAvailable = () => state.modelSource==='custom' ? !!state.userModel?.api_key : !!state.config?.model_configured;
const currentBuiltinCase = (path=state.path) => state.project?.builtin_case?.cases?.find(item=>item.path===path)||null;
// The file result is the scoring source of truth. In particular, it contains
// the second validation after an automatic retry; a proposal may be an older
// review artifact and must never override the final score shown in the table.
const finalReferenceValidation = (path=state.path,proposal=null) => state.project?.file_results?.[path]?.reference_validation||proposal?.reference_validation||state.project?.proposals?.[path]?.reference_validation||null;
const escapeHtml = text => String(text).replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
function officialUrl(value) {
  try {
    const url=new URL(value);
    return url.protocol==='https:' && url.hostname==='developer.huawei.com'?url.href:null;
  } catch(_error) {return null;}
}
function showGlobalFiles() {
  $('result-scope').value='global';
  $('result-granularity').value='file';
  renderResults();
}
async function showCurrentFileApi(path=state.path,line=null) {
  if(!path)return;
  $('result-scope').value='file';
  $('result-granularity').value='api';
  await openFile(path,line,state.view);
}
let toastTimer;
function toast(message, error=false) { $('toast').textContent=message; $('toast').classList.toggle('error',error); $('toast').hidden=false; clearTimeout(toastTimer); toastTimer=setTimeout(()=>$('toast').hidden=true,error?8000:4500); }
async function api(path, options={}) {
  const headers={'X-ApiPilot':'1',...options.headers};
  if(options.body && !(options.body instanceof FormData)) { headers['Content-Type']='application/json'; options.body=JSON.stringify(options.body); }
  const response=await fetch('/api'+path,{...options,headers});
  const data=await response.json().catch(()=>({detail:'服务返回了无效响应。'}));
  if(!response.ok) {
    if(response.status===401 && !$('login-dialog').open) $('login-dialog').showModal();
    const detail=Array.isArray(data.detail)?data.detail.map(e=>e.msg).join('；'):data.detail;
    throw new Error(detail||'请求失败，请稍后重试。');
  }
  return data;
}
function protect(fn) { return (...args)=>{ try { return Promise.resolve(fn(...args)).catch(error=>toast(error.message,true)); } catch(error) { toast(error.message,true); } }; }
function versions() { return {source:Number($('source-version').value), target:Number($('target-version').value)}; }
function samePlan() {
  const selected=versions(), saved=state.project?.file_plans?.[state.path]||state.project?.plan;
  return (state.project?.target_system||'harmonyos')===targetSystem() && saved?.source===selected.source && saved?.target===selected.target;
}
let versionRequest=0;
async function validateVersions() {
  const revision=++versionRequest;
  state.plan=null; controls();
  try {
    const plan=await api('/versions',{method:'POST',body:versions()});
    if(revision!==versionRequest) return;
    state.plan=plan;
    $('version-note').classList.remove('invalid');
    $('version-note').textContent=(plan.target!==plan.effective_target?`API ${plan.target} 无独立变更，按 API ${plan.effective_target} 的变更集处理。`:'')+plan.message;
  } catch(error) { if(revision!==versionRequest)return; $('version-note').textContent=error.message; $('version-note').classList.add('invalid'); }
  controls(); renderReview(); renderResults();
}
function controls() {
  const working=busy() || state.saving, locked=working || state.editing;
  const fileLocked=fileOperationBlocked() || state.saving || state.editing;
  const supported=targetSystem()==='harmonyos';
  const ready=!!state.project && !!state.plan && !locked && supported;
  const builtinPlaceholders=state.project?.builtin_case?.cases?.some(item=>item.placeholder);
  $('run-all').disabled=!ready;
  $('run-all').title=!supported?'Android 适配暂未支持':builtinPlaceholders?'检测已填充用例并跳过占位文件；每个用例使用各自的 SDK 区间':'检测全部源码；内置用例会分别使用各自的 SDK 区间';
  $('run-file').disabled=!ready || !!currentBuiltinCase()?.placeholder || !state.project?.files.find(file=>file.path===state.path)?.source;
  const stoppable=activeJob() && state.project?.job?.scope==='all';
  $('stop-job').hidden=!stoppable;
  $('stop-job').disabled=!stoppable || !!state.project?.job?.cancel_requested;
  $('stop-job').textContent=state.project?.job?.cancel_requested?'正在停止…':'■ 停止';
  const hasProjectCache=!!state.project && (!!state.project.findings.length || !!Object.keys(state.project.proposals||{}).length || !!Object.keys(state.project.file_results||{}).length || !!state.project.job?.status);
  const hasFileCache=!!state.path && (!!state.project?.findings.some(item=>item.file===state.path) || !!state.project?.proposals?.[state.path] || !!state.project?.file_results?.[state.path]);
  ['upload-files','upload-folder','source-version','target-version','target-system','project-select'].forEach(id=>$(id).disabled=locked);
  $('file-search').disabled=locked;
  $('download').disabled=!state.project || locked;
  $('delete-project').disabled=!state.project || locked;
  $('reload-case').hidden=!state.project?.builtin_case;
  $('reload-case').disabled=locked;
  $('export-report').disabled=!state.project || (!state.project.findings.length && !Object.values(state.project.file_results||{}).some(result=>result.status==='no_changes'));
  $('download-file').disabled=!state.file || fileLocked;
  $('clear-project-cache').disabled=!hasProjectCache || locked;
  $('clear-file-cache').disabled=!hasFileCache || fileLocked;
  $('clear-file-cache').hidden=state.editing;
  $('regenerate').disabled=!ready || !modelAvailable() || !state.project?.files.find(file=>file.path===state.path)?.source;
  const reviewable=state.file?.proposal?.status==='pending' && !fileLocked && samePlan();
  const builtin=!!currentBuiltinCase();
  const regressionPassed=builtin || state.file?.proposal?.regression_test?.passed===true;
  const referencePassed=!builtin || finalReferenceValidation(state.path,state.file?.proposal)?.passed===true;
  $('accept').disabled=!reviewable || !regressionPassed || !referencePassed;
  $('accept').title=!referencePassed?'只有与固定正确结果功能等价或语义一致才能接受':!regressionPassed?'只有修复前后输入/输出回归测试通过后才能接受':'接受修复并写入当前项目副本';
  $('reject').disabled=!reviewable;
  $('edit-code').hidden=state.editing;
  $('edit-code').disabled=!state.file || state.file.binary || fileLocked;
  $('edit-actions').hidden=!state.editing;
  $('cancel-edit').disabled=state.saving;
  $('save-edit').disabled=state.saving || !editingNeedsSave();
  document.querySelectorAll('#result-body button').forEach(button=>button.disabled=state.editing);
  updateDiffControls();
}
function updateModelUi() {
  const custom=state.modelSource==='custom' && !!state.userModel;
  $('model-status').textContent=custom?`${state.userModel.provider.toUpperCase()} · ${state.userModel.model}`:(state.config?.model_configured?'系统模型':'未配置');
  $('model-notice').hidden=modelAvailable();
  $('model-notice').textContent='当前没有可用模型：可以检测 API 名称匹配候选，但不会进行语义确认或生成修复方案。请点击右上角“模型服务”配置。';
  controls();
}
function populateModelNames(selected) {
  const picker=$('model-name');picker.replaceChildren();
  for(const name of MODEL_OPTIONS[$('model-provider').value]||[])picker.add(new Option(name,name));
  if(selected && [...picker.options].some(option=>option.value===selected))picker.value=selected;
}
function updateModelForm() {
  const custom=$('model-source').value==='custom';
  $('custom-model-fields').hidden=!custom;
  $('clear-user-model').hidden=!custom && state.modelSource==='system';
  if(custom)populateModelNames(state.userModel?.model);
}
function openModelDialog() {
  $('model-error').textContent='';
  $('model-source').value=state.modelSource;
  $('model-provider').value=state.userModel?.provider||'deepseek';
  $('model-api-key').value='';
  updateModelForm();
  $('model-dialog').showModal();
}
function closeModelDialog() {
  $('model-api-key').value='';
  $('model-dialog').close();
}
function renderProjectPicker() {
  const picker=$('project-select');picker.replaceChildren();
  picker.add(new Option('选择内置用例目录或导入项目',''));
  const builtin=document.createElement('optgroup');builtin.label='内置资源';
  builtin.append(new Option(`▱ 内置测试用例（${state.cases.length} 个文件）`,'case:all'));
  picker.append(builtin);
  const uploaded=document.createElement('optgroup');uploaded.label='已导入项目';
  state.projects.filter(project=>!project.builtin_case).forEach(project=>uploaded.append(new Option(project.name,project.id)));
  if(uploaded.children.length)picker.append(uploaded);
  picker.value=state.project?.builtin_case?'case:all':state.project?.id||'';
}
function renderTree() {
  const container=$('file-tree'); container.replaceChildren();
  const files=state.project?.files||[];
  const sourceTotal=files.filter(file=>file.source).length;
  $('file-count').textContent=files.length;
  $('source-count').textContent=files.length?`${sourceTotal} 个可检测源码文件`:'等待导入';
  $('source-count').disabled=!sourceTotal;
  $('project-meta').textContent=state.project?`${files.length} 个文件 · 跳过 ${state.project.ignored} 个依赖/敏感文件`:'可直接选择内置测试用例，无需上传';
  const builtin=currentBuiltinCase();
  $('case-notice').hidden=!builtin;
  if(builtin) {
    $('case-title').textContent=`${builtin.id} · ${builtin.title}`;
    $('case-hint').textContent=builtin.placeholder?'当前文件尚未填充测试源码。可点击“编辑代码”填入；保存会覆盖服务器上的对应模板。':`测试版本：API ${builtin.source} → API ${builtin.target}。手动编辑并保存会覆盖对应本地模板；接受修复仍只更新当前会话副本。`;
    $('case-notice').classList.toggle('placeholder',builtin.placeholder);
  }
  if(!files.length) { container.innerHTML='<div class="tree-empty">导入项目后<br>在这里浏览源码</div>'; return; }
  const filter=$('file-search').value.toLowerCase();
  const tree={children:new Map()};
  for(const file of files.filter(file=>file.path.toLowerCase().includes(filter))) {
    let node=tree;
    const itemCase=state.project?.builtin_case?.cases?.find(item=>item.path===file.path);
    const parts=itemCase?[`${itemCase.id} · ${itemCase.filename}`]:file.path.split('/');
    parts.forEach((part,index)=>{
      if(!node.children.has(part)) node.children.set(part,{children:new Map()});
      node=node.children.get(part);
      if(index===parts.length-1) node.file=file;
    });
  }
  function branch(node,parent) {
    for(const [name,child] of [...node.children].sort((a,b)=>Number(!!a[1].file)-Number(!!b[1].file)||a[0].localeCompare(b[0]))) {
      if(child.file) {
        const button=document.createElement('button'); button.className='tree-file';
        button.classList.toggle('active',child.file.path===state.path); button.title=child.file.path;
        button.setAttribute('aria-current',child.file.path===state.path?'true':'false');
        button.innerHTML=`<span class="file-symbol">${child.file.source?'TS':'▤'}</span><span>${escapeHtml(name)}</span>`;
        if(state.project.proposals[child.file.path]?.status==='pending') button.insertAdjacentHTML('beforeend','<span class="pending-marker">●</span>');
        if(state.project.file_results?.[child.file.path]?.status==='edited') button.insertAdjacentHTML('beforeend','<span class="edited-marker">✎</span>');
        button.disabled=state.editing && child.file.path!==state.path;
        button.onclick=protect(()=>showCurrentFileApi(child.file.path)); parent.append(button);
      } else {
        const details=document.createElement('details'); details.open=true;
        const summary=document.createElement('summary'); summary.className='tree-folder';
        summary.innerHTML='<span class="folder-icon">▱</span>'+escapeHtml(name);
        const children=document.createElement('div'); children.className='tree-children';
        details.append(summary,children); parent.append(details); branch(child,children);
      }
    }
  }
  branch(tree,container);
  if(!tree.children.size) container.innerHTML='<div class="tree-empty">没有匹配的文件</div>';
}
function highlight(code) {
  const pattern=/(\/\/.*|\/\*.*?\*\/)|("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|(\b(?:import|from|export|default|class|interface|struct|const|let|var|return|if|else|for|while|new|void|private|public|async|await|try|catch|throw|this|true|false|null|undefined|extends|implements|function)\b)|(\b\d+(?:\.\d+)?\b)|(@[A-Za-z]+)/g;
  let result='',last=0;
  for(const match of code.matchAll(pattern)) {
    result+=escapeHtml(code.slice(last,match.index));
    const token=match[1]?'comment':match[2]?'string':match[3]?'keyword':match[4]?'number':'decorator';
    result+=`<span class="token-${token}">${escapeHtml(match[0])}</span>`;last=match.index+match[0].length;
  }
  return result+escapeHtml(code.slice(last));
}
function editingDirty() {
  const editor=document.getElementById('source-editor');
  return !!(state.editing && editor && editor.value!==state.editBaseline);
}
function editingNeedsSave() {
  return editingDirty() || !!(state.editing && state.file?.template_dirty);
}
function updateEditStatus() {
  if(!state.editing)return;
  const editor=document.getElementById('source-editor'), lines=editor.value.split(/\r?\n/).length;
  $('edit-state').textContent=state.saving?'正在保存…':editingDirty()?'未保存':state.file?.template_dirty?'待写入本地模板':'尚未修改';
  $('edit-state').classList.toggle('dirty',editingNeedsSave());
  $('editor-lines').textContent=`${lines} 行　·　UTF-8　|　可编辑`;
  controls();
}
function renderSourceEditor() {
  const container=$('editor-content');
  container.innerHTML='<div class="source-editor-shell"><label class="sr-only" for="source-editor">编辑当前文件代码</label><textarea id="source-editor" class="source-editor" spellcheck="false" autocomplete="off" autocapitalize="off" aria-describedby="edit-guidance"></textarea><div class="edit-guidance" id="edit-guidance"></div></div>';
  const editor=document.getElementById('source-editor');editor.value=state.editBaseline;
  document.getElementById('edit-guidance').textContent=state.project?.builtin_case?'保存会覆盖服务器本地的当前内置用例模板，并清除当前文件的旧检测结果。其他已打开会话需重新载入。Ctrl / ⌘ + S 保存；Tab 插入两个空格。':'编辑的是网页项目副本，不会覆盖上传来源。保存后当前文件需要重新检测。Ctrl / ⌘ + S 保存；Tab 插入两个空格。';
  editor.oninput=updateEditStatus;
  editor.onkeydown=event=>{
    if((event.ctrlKey||event.metaKey) && event.key.toLowerCase()==='s') {event.preventDefault();saveEditing();return;}
    if(event.key==='Escape') {event.preventDefault();cancelEditing();return;}
    if(event.key==='Tab') {
      event.preventDefault();editor.setRangeText('  ',editor.selectionStart,editor.selectionEnd,'end');updateEditStatus();
    }
  };
  updateEditStatus();editor.focus();
}
function startEditing() {
  if(!state.file || state.file.binary || fileOperationBlocked())return;
  state.view='source';state.editing=true;
  // textarea normalizes line endings to LF; the backend restores the original style.
  state.editBaseline=state.file.content.replace(/\r\n/g,'\n').replace(/\r/g,'\n');state.revealLine=null;
  renderCode(null);renderTree();renderResults();renderReview();controls();
}
function leaveEditing() {
  state.editing=false;state.saving=false;state.editBaseline='';
}
function cancelEditing() {
  if(!state.editing || state.saving)return;
  if(editingDirty() && !confirm('放弃当前文件尚未保存的修改？'))return;
  leaveEditing();renderCode(null);renderTree();renderResults();renderReview();controls();
}
async function saveEditing() {
  if(!state.editing || state.saving || !editingNeedsSave())return;
  const content=document.getElementById('source-editor').value, path=state.path, projectId=state.project.id;
  state.saving=true;updateEditStatus();
  try {
    const project=await api(`/projects/${projectId}/file`,{method:'PUT',body:{path,content,base_hash:state.file.base_hash,template_hash:state.file.template_hash}});
    if(projectId!==state.project?.id || path!==state.path)return;
    state.project=project;
    state.projects=state.projects.map(item=>item.id===project.id?project:item);
    leaveEditing();renderProjectPicker();renderTree();renderResults();renderReview();
    await openFile(path);
    const saved=project.saved_file;
    if(saved.template_changed) toast('代码已保存，并覆盖内置用例本地模板。其他已打开会话需重新载入。');
    else if(saved.changed) toast('代码已保存到网页项目副本，请重新检测当前文件。');
    else toast(saved.local_template?'内置用例本地模板已是最新内容。':'代码没有变化。');
  } catch(error) {state.saving=false;updateEditStatus();toast(error.message,true);}
}
function updateDiffControls() {
  const message=DiffView.message({file:state.file,result:state.project?.file_results?.[state.path],job:state.project?.job,path:state.path,samePlan:samePlan(),placeholder:currentBuiltinCase()?.placeholder});
  const available=!!state.file?.diff;
  $('view-source').disabled=state.editing;
  $('view-diff').disabled=state.editing || !available;
  $('view-diff').title=message || '查看本次方案的修复前后对照';
  $('diff-notice').hidden=state.editing || !message || !state.file;
  $('diff-notice').textContent=message;
  $('diff-toolbar').hidden=state.editing || !available || state.view!=='diff';
  const count=state.diff?.changes.length||0;
  $('diff-count').textContent=count?`(${count})`:'';
  $('diff-status').textContent=statusNames[state.file?.proposal?.status]||'';
  $('diff-status').className=`status-badge ${state.file?.proposal?.status||''}`;
  $('diff-summary').textContent=state.diff?(count?`共 ${count} 处修改 · +${state.diff.added} 行 / −${state.diff.removed} 行`:'仅换行格式变化 · 无行级增删'):'';
  $('change-position').textContent=count?`${state.change+1} / ${count}`:'无行级差异';
  $('previous-change').disabled=state.change<=0;
  $('next-change').disabled=state.change<0 || state.change>=count-1;
}
function scrollEditorTo(target) {
  if(!target)return;
  const container=$('editor-content');
  // Scroll only the editor, never the entire page/results table.
  container.scrollTop+=target.getBoundingClientRect().top-container.getBoundingClientRect().top-container.clientHeight/2+11;
}
function jumpChange(direction) {
  const count=state.diff?.changes.length||0;
  if(!count)return;
  state.change=Math.max(0,Math.min(count-1,state.change+direction));
  state.revealLine=null;
  renderCode();
  scrollEditorTo($('editor-content').querySelector(`[data-change="${state.change}"]`));
}
function renderCode(lineToReveal=state.revealLine) {
  const container=$('editor-content');
  if(!state.file) return;
  container.classList.toggle('editing',state.editing);
  state.revealLine=lineToReveal;
  $('file-tab').innerHTML='<span class="file-symbol">&lt;/&gt;</span><span>'+escapeHtml(state.path.split('/').pop())+'</span>';
  $('breadcrumbs').textContent=state.path;
  $('view-source').classList.toggle('selected',state.view==='source');
  $('view-source').textContent='当前代码';
  $('view-diff').classList.toggle('selected',state.view==='diff');
  $('view-source').setAttribute('aria-pressed',String(state.view==='source'));
  $('view-diff').setAttribute('aria-pressed',String(state.view==='diff'));
  updateDiffControls();
  $('editor-language').textContent=state.path.endsWith('.ets')?'ArkTS':state.path.split('.').pop().toUpperCase();
  if(state.file.binary) { container.innerHTML='<div class="editor-empty"><h2>资源文件</h2><p>此文件不支持源码预览，将原样保留在下载项目中。</p></div>'; $('editor-lines').textContent='二进制资源 · 原样保留'; return; }
  if(state.editing) {renderSourceEditor();return;}
  const comparing=state.view==='diff' && !!state.diff;
  state.split=comparing && container.clientWidth>=560;
  const rows=comparing?(state.split?state.diff.split:state.diff.unified):state.file.content.split(/\r?\n/).map((text,index)=>({kind:'context',old:index+1,new:index+1,text}));
  const revealIndex=lineToReveal!==null?rows.findIndex(row=>(state.split?row.left?.old:row.old)===lineToReveal):-1;
  if(revealIndex>=state.visibleLines) state.visibleLines=revealIndex+100;
  if(comparing && state.change>=0) {
    const block=state.diff.changes[state.change];
    state.visibleLines=Math.max(state.visibleLines,(state.split?block.splitEnd:block.end)+20);
  }
  const selected=change=>comparing && change!==null && change===state.change?' active-change':'';
  const table=(body,label)=>`<table class="code-table" aria-label="${label}"><tbody>${body}</tbody></table>`;
  const textCell=row=>`<td class="line-sign">${row?.kind==='delete'?'−':row?.kind==='add'?'+':''}</td><td class="line-code">${row?(row.kind==='context'?highlight(row.text):escapeHtml(row.text)):' '} </td>`;
  const visible=rows.slice(0,state.visibleLines);
  if(state.split) {
    const pane=(side,label)=>`<div class="diff-pane" tabindex="0" aria-label="${label}代码滚动区域">${table(visible.map(pair=>{
      const row=pair[side];
      const focused=lineToReveal!==null && lineToReveal===pair.left?.old;
      return `<tr class="${row?.kind||'diff-gap'}${selected(pair.change)}${focused?' highlight':''}" data-change="${pair.change??''}" data-line="${pair.left?.old||''}"><td class="line-number">${(side==='left'?row?.old:row?.new)||''}</td>${textCell(row)}</tr>`;
    }).join(''),label)}</div>`;
    container.innerHTML='<div class="diff-headings"><span>修复前 <small>− 删除</small></span><span>修复后 <small>+ 新增</small></span></div><div class="split-diff">'+pane('left','修复前')+pane('right','修复后')+'</div>';
    const panes=[...container.querySelectorAll('.diff-pane')];
    // Vertical scrolling is shared; horizontal scrolling follows the active pane.
    panes.forEach((pane,index)=>pane.addEventListener('scroll',()=>{
      const other=panes[1-index];
      const limit=other.scrollWidth-other.clientWidth;
      const next=pane.scrollLeft/Math.max(1,pane.scrollWidth-pane.clientWidth)*limit;
      if(Math.abs(other.scrollLeft-next)>1)other.scrollLeft=next;
    }));
  } else {
    container.innerHTML=(comparing?'<div class="unified-heading">修复前 / 修复后 <span>− 删除 · + 新增</span></div>':'')+table(visible.map(row=>`<tr class="${row.kind}${selected(row.change)}${lineToReveal!==null && lineToReveal===row.old?' highlight':''}" data-change="${row.change??''}" data-line="${row.old||''}"><td class="line-number">${row.old||''}</td>${comparing?`<td class="line-number">${row.new||''}</td>`:''}${textCell(row)}</tr>`).join(''),comparing?'修复对比（单栏）':'代码预览');
  }
  if(rows.length>state.visibleLines) { const more=document.createElement('div');more.className='code-more'; const button=document.createElement('button');button.className='button secondary';button.textContent=`显示更多代码（${state.visibleLines} / ${rows.length} 行）`;button.onclick=()=>{const top=container.scrollTop;state.visibleLines+=600;renderCode();container.scrollTop=top;};more.append(button);container.append(more); }
  $('editor-lines').textContent=comparing?`${state.split?'左右对比 · 同步滚动':'单栏对比'}　|　UTF-8 · 只读`:`${state.file.content.split('\n').length} 行　 ·　 UTF-8　 |　 只读预览`;
  if(lineToReveal!==null)scrollEditorTo(container.querySelector('.highlight'));
}
function renderReview() {
  const proposal=state.file?.proposal;
  const regression=proposal?.regression_test;
  const validation=finalReferenceValidation(state.path,proposal);
  const pending=proposal?.status==='pending';
  const dismissed=proposal && state.dismissedProposal===proposal.id;
  $('review-bar').hidden=state.editing || !state.file?.diff || dismissed;
  $('accept').hidden=!pending;
  $('reject').hidden=!pending;
  $('dismiss-review').hidden=!proposal || !['pending','accepted','rejected'].includes(proposal.status);
  $('advice').hidden=state.editing || !proposal || dismissed;
  $('regression-test').hidden=state.editing || !!currentBuiltinCase() || !regression || dismissed;
  $('reference-validation').hidden=state.editing || !validation || !currentBuiltinCase() || dismissed;
  if(proposal) $('advice-text').textContent=proposal.advice;
  if(regression) {
    const rate=`${(regression.match_rate*100).toFixed(2)}%`;
    $('regression-summary').textContent=`${regression.passed?'✓ 通过':'✗ 未通过'} · ${regression.name} · ${regression.matched}/${regression.total} 场景一致`;
    $('regression-meta').textContent=`${regression.description}\n匹配率：${rate}。${regression.calculation}\n注：这是模型生成的静态输入/输出推演；生成的代码仍需在实际 HarmonyOS 测试环境执行。`;
    $('regression-cases').textContent=regression.cases.map(item=>`${item.matched?'✓':'✗'} ${item.name}\n输入: ${JSON.stringify(item.input)}\n修复前: ${JSON.stringify(item.original_output)}\n修复后: ${JSON.stringify(item.modified_output)}`).join('\n\n');
    $('regression-code').textContent=regression.test_code;
  }
  if(validation) {
    const confidence={high:'高',medium:'中',low:'低'}[validation.confidence]||validation.confidence;
    $('reference-summary').textContent=`${validation.passed?'✓ 优化正确':'✗ 优化不正确'} · 固定正确结果语义对比 · ${confidence}置信度`;
    $('reference-meta').textContent=`判定标准：${validation.criterion}\n评审方式：独立模型语义评审，不进行代码文本逐字匹配。`;
    $('reference-dimensions').replaceChildren(...(validation.dimensions||[]).map(item=>{
      const row=document.createElement('div');row.className=`reference-dimension ${item.passed?'passed':'failed'}`;
      const title=document.createElement('strong');title.textContent=`${item.passed?'✓':'✗'} ${item.name}`;
      const evidence=document.createElement('span');evidence.textContent=item.evidence;
      row.append(title,evidence);return row;
    }));
    $('reference-analysis').textContent=`综合判断\n${validation.analysis}`;
    const risks=validation.risks||[];
    $('reference-risks').hidden=!risks.length;
    $('reference-risks').textContent=risks.length?`人工复核关注点：${risks.join('；')}`:'';
  }
  if(proposal) {
    const titles={pending:'修复方案待确认',accepted:'已接受 · 项目副本已更新',rejected:'已拒绝 · 原代码保持不变'};
    const builtin=!!currentBuiltinCase();
    const validationFailed=builtin && validation && !validation.passed;
    $('review-title').textContent=samePlan()?(pending && ((!builtin&&regression&&!regression.passed)||validationFailed)?'测试验证未通过 · 禁止接受':titles[proposal.status]||'无需适配'):'版本已改变，请重新检测后审阅';
    const passed=builtin?!validationFailed:regression?.passed;
    $('change-stats').textContent=pending?(passed?(builtin?'固定正确结果语义对比已通过；接受后才写入当前项目副本。':'输入/输出回归测试已通过；接受后才写入当前项目副本。'):'测试验证未通过；请查看专业判定分析后拒绝或重新生成方案。'):'保留本次对比；再次检测或重新生成后替换。';
  }
  controls();
}
async function openFile(path,line=null,requestedView='auto') {
  if(!state.project) return;
  const builtin=state.project?.builtin_case?.cases?.find(item=>item.path===path);
  if(builtin && path!==state.path) {
    $('source-version').value=String(builtin.source);$('target-version').value=String(builtin.target);
    await validateVersions();
  }
  const projectId=state.project.id, revision=++state.fileRequest;
  const file=await api(`/projects/${projectId}/file?path=${encodeURIComponent(path)}`);
  if(revision!==state.fileRequest || projectId!==state.project?.id) return;
  state.path=path;state.file=file;state.visibleLines=600;
  state.diff=file.diff?DiffView.build(file.diff):null;
  state.change=state.diff?.changes.length?0:-1;
  if(line!==null && state.diff) {
    const location=DiffView.locate(state.diff,line);
    if(location.change>=0)state.change=location.change;
  }
  state.revealLine=line;
  state.view=requestedView==='source'?'source':requestedView==='diff'&&file.diff?'diff':file.diff?'diff':'source';
  renderTree();renderCode(line);renderReview();renderResults();
  if(line===null && state.change>=0)scrollEditorTo($('editor-content').querySelector(`[data-change="${state.change}"]`));
}
function resultNotice() {
  const project=state.project,job=project?.job;
  if(!job?.status || busy())return null;
  if(!samePlan())return {message:'SDK 版本已改变，请重新检测。',detail:'下方保留的是上次检测结果，不代表当前选择的版本。',kind:'warning'};
  const result=project.file_results?.[state.path];
  if(result?.status==='edited') {
    return {message:'代码已手动修改，请重新检测当前文件',detail:'该文件之前的检测结果和修复方案已经清除，其他文件不受影响。',kind:'warning'};
  }
  if(result?.status==='test_failed') {
    const reference=result.reference_validation;
    return {message:reference&&!reference.passed?'固定正确结果语义对比未通过':'修复前后输入/输出回归测试未通过',detail:reference?.analysis||'该方案已禁止接受；请查看测试验证详情后拒绝或重新生成。',kind:'error'};
  }
  if(result?.status==='no_changes' && ['completed','partial','stopped'].includes(job.status)) {
    const plan=project.file_plans?.[state.path]||project.plan;
    return {message:NO_ADAPTATION_MESSAGE,detail:`当前文件：${state.path} · API ${plan.source} → API ${plan.target}。结论仅覆盖所选版本的知识库规则，仍需编译验证。`,kind:'success'};
  }
  if(job.no_changes && job.status==='completed' && (!state.path || job.paths?.includes(state.path))) {
    return {message:NO_ADAPTATION_MESSAGE,detail:'本次检测范围内无需修改，原始代码保持不变。',kind:'success'};
  }
  return null;
}
function renderResults() {
  const all=state.project?.findings||[];
  const job=state.project?.job;
  const currentOnly=$('result-scope').value==='file';
  const fileView=$('result-granularity').value==='file';
  const scoped=currentOnly?all.filter(item=>item.file===state.path):all;
  const notice=currentOnly?resultNotice():(job?.no_changes?{message:NO_ADAPTATION_MESSAGE,detail:'本次全局检测范围内无需修改，原始代码保持不变。',kind:'success'}:null);
  $('result-notice').hidden=!notice;
  if(notice) {
    $('result-notice').className=`result-notice ${notice.kind}`;
    $('result-notice-message').textContent=notice.message;
    $('result-notice-detail').textContent=notice.detail;
  }
  const filter=$('result-filter').value;
  const rows=scoped.filter(item=>filter==='all'||item.status===filter);
  const fileEntriesAll=Object.entries(state.project?.file_results||{})
    .filter(([path])=>!currentOnly||path===state.path);
  const fileEntries=fileEntriesAll.filter(([_path,result])=>
    filter==='all'||(filter==='unchanged'&&result.status==='no_changes')||result.status===filter);
  const scopedFiles=new Set(scoped.map(item=>item.file));
  const resultOnlyEntries=Object.entries(state.project?.file_results||{})
    .filter(([path])=>!scopedFiles.has(path)&&(!currentOnly||path===state.path))
    .filter(([_path,result])=>filter==='all'||(filter==='unchanged'&&result.status==='no_changes')||result.status===filter);
  const allResultOnlyEntries=Object.entries(state.project?.file_results||{})
    .filter(([path])=>!scopedFiles.has(path)&&(!currentOnly||path===state.path));
  $('result-count').textContent=fileView?fileEntriesAll.length:scoped.length+allResultOnlyEntries.length;
  const pending=fileView?fileEntriesAll.filter(([_path,result])=>result.status==='pending').length:scoped.filter(item=>item.status==='pending').length;
  const accuracy=job?.accuracy;
  $('result-summary').textContent=state.project?.job?.status?`${currentOnly?'当前文件':fileView?`${fileEntriesAll.length} 个检测文件`:`${new Set([...scoped.map(item=>item.file),...allResultOnlyEntries.map(([path])=>path)]).size} 个关联文件`} · ${pending} 个${fileView?'文件':'位置'}待审阅${accuracy?` · 优化正确 ${accuracy.correct}/${accuracy.total} · 准确率 ${accuracy.percentage.toFixed(2)}%`:''}`:'等待开始检测';
  $('result-primary-heading').textContent=fileView?'检测文件 / 汇总':'API / 变更说明';
  $('result-position-heading').textContent=fileView?'检测位置':'位置';
  $('result-detail-heading').textContent=fileView?'检测详情':'变更详情';
  const showAccuracy=!currentOnly && job?.scope==='all' && accuracy && ['completed','partial','stopped'].includes(job.status);
  $('accuracy-card').hidden=!showAccuracy;
  if(showAccuracy) {
    const builtin=!!state.project?.builtin_case;
    const percentage=Number(accuracy.percentage)||0;
    const target=Number(accuracy.target_percentage)||80;
    const reached=builtin&&(accuracy.target_reached??percentage>=target);
    $('accuracy-card').className=`accuracy-card ${builtin&&!reached?'not-reached':'reached'}`;
    $('accuracy-title').textContent=builtin?'全局代码优化准确率':'全局回归测试通过率';
    $('accuracy-percentage').textContent=`${percentage.toFixed(2)}%`;
    $('accuracy-target-status').hidden=!builtin;
    $('accuracy-target-status').textContent=builtin?(reached?`✓ 已达到 ${target}% 目标`:`✗ 未达到 ${target}% 目标`):'';
    $('accuracy-correct-label').textContent=builtin?'优化正确':'测试通过';
    $('accuracy-incorrect-label').textContent=builtin?'优化不正确':'测试不通过';
    $('accuracy-total-label').textContent=builtin?'样本总数':'修复方案总数';
    $('accuracy-correct').textContent=accuracy.correct;
    $('accuracy-incorrect').textContent=accuracy.incorrect??Math.max(0,accuracy.total-accuracy.correct);
    $('accuracy-total').textContent=accuracy.total;
    $('accuracy-progress').value=Math.max(0,Math.min(100,percentage));
    $('accuracy-target-marker').hidden=!builtin;
    $('accuracy-target-label').hidden=!builtin;
    $('accuracy-calculation').textContent=`统计粒度：检测文件，每个文件只计分一次。${accuracy.calculation} 判定标准：${accuracy.criterion}`;
  }
  const body=$('result-body');body.replaceChildren();
  $('result-judgment-heading').textContent=state.project?.builtin_case?'准确率判定':'测试结果';
  const resultJudgment=(path,showDecision=true)=>{
    if(!showDecision)return '<span class="result-unavailable">见“按检测文件”</span>';
    if(state.project?.builtin_case) {
      const validation=finalReferenceValidation(path);
      if(!validation)return '<span class="status-badge accuracy-pending">未评审</span>';
      return validation.passed?'<span class="status-badge accuracy-pass">✓ 优化正确</span>':'<span class="status-badge accuracy-fail">✗ 优化不正确</span>';
    }
    const regression=state.project?.proposals?.[path]?.regression_test;
    if(regression)return regression.passed?'<span class="status-badge accuracy-pass">✓ 测试通过</span>':'<span class="status-badge accuracy-fail">✗ 测试不通过</span>';
    if(state.project?.file_results?.[path]?.status==='no_changes')return '<span class="result-unavailable">无需测试</span>';
    return '<span class="status-badge accuracy-pending">未测试</span>';
  };
  const appendFileSummary=([path,result])=>{
    const findings=all.filter(item=>item.file===path);
    const positions=new Set(findings.map(item=>`${item.line}:${item.column}`)).size;
    const plan=state.project.file_plans?.[path]||state.project.plan||{};
    const builtin=state.project?.builtin_case?.cases?.find(item=>item.path===path);
    const name=builtin?.id||path.split('/').pop();
    const statusLabel=statusNames[result.status]||result.status;
    const tr=document.createElement('tr');
    tr.innerHTML=`<td><button class="result-link result-jump" title="${escapeHtml(path)}"><span class="result-api">${escapeHtml(name)}</span><span class="result-subtitle">${findings.length?`检测到 ${findings.length} 项 API 变更`:'未检测到 API 变更位置'}</span></button></td><td><button class="result-link result-path result-jump" title="${escapeHtml(path)}">${escapeHtml(path.split('/').pop())}</button></td><td><span class="status-badge">${positions} 个位置</span></td><td>${findings.length?'<button class="result-link file-api-detail">查看 API 明细 →</button>':'<span class="result-unavailable">无 API 明细</span>'}</td><td><span class="status-badge">API ${plan.source??'—'} → ${plan.target??'—'}</span></td><td><span class="status-badge ${escapeHtml(result.status)}">${escapeHtml(statusLabel)}</span></td><td>${resultJudgment(path)}</td>`;
    tr.querySelectorAll('.result-jump').forEach(button=>button.onclick=protect(()=>showCurrentFileApi(path)));
    const detail=tr.querySelector('.file-api-detail');
    if(detail)detail.onclick=protect(async()=>{$('result-granularity').value='api';$('result-scope').value='file';await openFile(path,null,state.view);renderResults();});
    body.append(tr);
  };
  const appendResultOnly=([path,result])=>{
      const plan=state.project.file_plans?.[path]||state.project.plan||{};
      const tr=document.createElement('tr');
      const noChange=result.status==='no_changes';
      const label=noChange?'无不兼容变更':result.status==='test_failed'?'测试验证未通过':'检测或修复未完成';
      const detail=noChange?NO_ADAPTATION_MESSAGE:(result.message||'当前样本未产生可展示的检测位置或修复方案。');
      const statusLabel=statusNames[result.status]||result.status;
      const statusCell=noChange?'<span class="status-badge no_changes">无需适配</span>':`<span class="status-badge ${escapeHtml(result.status)}">${escapeHtml(statusLabel)}</span>`;
      tr.innerHTML=`<td><span class="result-api">${escapeHtml(label)}</span><span class="result-subtitle">${escapeHtml(detail)}</span></td><td><button class="result-link result-path result-jump" title="${escapeHtml(path)}">${escapeHtml(path.split('/').pop())}</button></td><td><span class="result-unavailable">—</span></td><td><span class="result-unavailable">${noChange?'无需变更':'查看判定分析'}</span></td><td><span class="status-badge">API ${plan.source??'—'} → ${plan.target??'—'}</span></td><td>${statusCell}</td><td>${resultJudgment(path,true)}</td>`;
      tr.querySelector('.result-jump').onclick=protect(()=>showCurrentFileApi(path));body.append(tr);
  };
  if(fileView && fileEntries.length) {
    fileEntries.forEach(appendFileSummary);
  } else if(!fileView && !rows.length && !resultOnlyEntries.length || fileView && !fileEntries.length) {
    const finished=job?.status==='completed';
    const failed=['partial','failed','interrupted'].includes(job?.status);
    const stopped=job?.status==='stopped';
    let message='尚未检测',detail='选择 SDK 版本并开始检测，结果将显示在这里。';
    if(currentBuiltinCase()?.placeholder) {message='测试源码待填充';detail='点击代码区域的“编辑代码”填入源码；保存会覆盖对应的服务器本地模板。';}
    else if(['queued','running'].includes(job?.status)) {message='正在检测，请稍候…';detail='完成后将在这里显示检测结论。';}
    else if(stopped) {message='任务已停止';detail='没有已完成的文件结果；未处理文件不会参与统计。';}
    else if(failed) {message='检测未完整完成，请查看错误详情';detail='未完成的检测不能视为无需适配。';}
    else if(notice) {message=notice.message;detail=notice.detail;}
    else if(finished) {message='未发现名称匹配候选';detail='当前仅完成候选检测，未进行语义确认，不能据此认定无需适配。';}
    if(filter!=='all')message='没有符合筛选条件的结果';
    body.innerHTML=`<tr><td colspan="7"><div class="results-empty"><span>◎</span>${escapeHtml(message)}<small>${escapeHtml(detail)}</small></div></td></tr>`;
  } else if(!fileView) {
    for(const item of rows.slice(0,1000)) {
      const tr=document.createElement('tr');
      const detail=officialUrl(item.url);
      const itemStatus=state.project.file_results?.[item.file]?.status==='no_changes'?'no_changes':item.status;
      const detailLink=detail?`<a class="result-link result-detail" href="${escapeHtml(detail)}" target="_blank" rel="noopener noreferrer" title="打开 HarmonyOS 官方变更日志">查看官方日志 ↗</a>`:'<span class="result-unavailable">暂无链接</span>';
      tr.innerHTML=`<td><button class="result-link result-jump" title="${escapeHtml(item.title)}"><span class="result-api">${escapeHtml(item.api)}</span><span class="result-subtitle">${escapeHtml(item.title)}</span></button></td><td><button class="result-link result-path result-jump" title="${escapeHtml(item.file)}">${escapeHtml(item.file.split('/').pop())}</button></td><td><button class="result-link position-link result-jump">L${item.line}:${item.column}</button></td><td>${detailLink}</td><td><span class="status-badge">API ${item.level}</span></td><td><span class="status-badge ${escapeHtml(itemStatus)}">${escapeHtml(statusNames[itemStatus]||itemStatus)}</span></td><td>${resultJudgment(item.file,false)}</td>`;
      tr.querySelectorAll('button.result-jump').forEach(button=>button.onclick=protect(()=>showCurrentFileApi(item.file,item.line)));
      tr.querySelectorAll('button').forEach(button=>button.disabled=state.editing);
      body.append(tr);
    }
    resultOnlyEntries.forEach(appendResultOnly);
    if(rows.length>1000) { const tr=document.createElement('tr');tr.innerHTML='<td colspan="7">仅展示前 1000 条，请导出报告查看全部结果。</td>';body.append(tr); }
  }
  $('job-status').hidden=!job?.status;
  if(job?.status) {
    $('job-message').textContent=samePlan()?job.message:'版本已改变，请重新检测；当前显示上次检测结果。';
    const reviewed=(job.paths||[]).map(path=>state.project.proposals[path]).filter(proposal=>['pending','accepted','rejected'].includes(proposal?.status));
    if(samePlan() && job.status==='completed' && reviewed.length && reviewed.every(proposal=>proposal.status!=='pending')) {
      $('job-message').textContent=`本次修复方案已审阅：${reviewed.filter(proposal=>proposal.status==='accepted').length} 个文件已接受，${reviewed.filter(proposal=>proposal.status==='rejected').length} 个已拒绝。`;
    }
    $('job-spinner').hidden=!['running','queued'].includes(job.status);
    $('job-progress').max=job.total||1;$('job-progress').value=job.completed||0;
    $('workflow-detect').classList.add('active');
    $('workflow-test').classList.toggle('active',Object.values(state.project.proposals).some(proposal=>proposal.regression_test||proposal.reference_validation)||Object.values(state.project.file_results||{}).some(result=>result.reference_validation));
    $('workflow-review').classList.toggle('active',Object.keys(state.project.proposals).length>0);
  } else { $('workflow-detect').classList.remove('active');$('workflow-test').classList.remove('active');$('workflow-review').classList.remove('active'); }
  $('job-errors').hidden=!job?.errors?.length;
  $('job-errors').textContent=(job?.errors||[]).map(item=>`${item.file}：${item.message}`).join('\n');
}
async function selectProject(project) {
  clearTimeout(state.poll); ++state.fileRequest;
  state.project=project;state.path=null;state.file=null;state.diff=null;state.change=-1;state.revealLine=null;state.dismissedProposal=null;
  $('file-search').value='';
  $('result-scope').value='global';
  $('result-granularity').value=project.builtin_case?'file':'api';
  $('result-filter').value='all';
  $('target-system').value=project.target_system||'harmonyos';updateSystemNote();
  if(project.plan && !project.builtin_case) { $('source-version').value=project.plan.source;$('target-version').value=project.plan.target; }
  renderProjectPicker();renderTree();renderResults();renderReview();
  const first=project.files.find(file=>file.source)||project.files[0];
  if(first) await openFile(first.path); else await validateVersions();
  if(['queued','running'].includes(project.job?.status)) schedulePoll();
}
function schedulePoll() { clearTimeout(state.poll);state.poll=setTimeout(poll,1200); }
async function poll() {
  const id=state.project?.id;
  if(!id)return;
  try {
    const selectedWasComplete=fileCompleted();
    const project=await api(`/projects/${id}`);
    if(id!==state.project?.id)return;
    state.project=project;renderTree();renderResults();controls();
    if(!selectedWasComplete && fileCompleted() && !state.editing && !state.saving)await openFile(state.path);
    if(['queued','running'].includes(project.job?.status)) schedulePoll();
    else { if(state.path&&!state.editing&&!state.saving)await openFile(state.path);toast(project.job.message,!['completed','stopped'].includes(project.job.status)); }
  } catch(error) { toast('状态更新失败：'+error.message,true);if(id===state.project?.id)state.poll=setTimeout(poll,5000); }
}
async function importProject(endpoint,body) {
  if(busy())return;
  state.importing=true;controls();toast('正在导入并检查项目文件…');
  try {
    const project=await api(endpoint,{method:'POST',body});
    state.projects.unshift(project);
    await selectProject(project);
    toast(`已导入 ${project.files.length} 个文件，跳过 ${project.ignored} 个依赖或敏感文件。`);
  } finally { state.importing=false;controls(); }
}
async function openBuiltinCases(reset=false) {
  if(busy())return;
  state.importing=true;controls();
  try {
    const project=await api(`/test-cases/open${reset?'?reset=true':''}`,{method:'POST'});
    state.projects=state.projects.filter(item=>item.id!==project.id);
    state.projects.unshift(project);
    await selectProject(project);
    const pending=project.builtin_case.cases.filter(item=>item.placeholder).length;
    toast(`已打开内置测试用例目录，共 ${project.files.length} 个文件${pending?`，${pending} 个待填充`:''}。`);
  } finally {state.importing=false;controls();renderResults();}
}
async function uploadFiles(files) {
  if(!files.length)return;
  const form=new FormData();let count=0,total=0;
  for(const file of files) {
    const path=file.webkitRelativePath||file.name;
    // Skip excluded dependencies before sending to avoid multipart/size limits.
    if(path.split('/').some(part=>['.git','.svn','.idea','.hvigor','.venv','node_modules','oh_modules','build','__pycache__'].includes(part.toLowerCase())) || /(^|\/)\.env[^/]*$/i.test(path) || /\.(pem|key|p12|pfx|keystore|cer)$/i.test(path) || /(^|\/)(local\.properties|id_rsa|id_ed25519)$/i.test(path)) continue;
    count++;total+=file.size;
    if(count>1000 || total>50*1024*1024 || file.size>5*1024*1024) throw new Error('最多上传 1000 个文件、总计 50 MB；单文件最大 5 MB。');
    form.append('files',file,path);
  }
  if(!count)throw new Error('所选内容均为依赖或敏感文件，没有可导入源码。');
  form.append('client_ignored',String(files.length-count));
  await importProject('/projects/upload',form);
}
async function run(scope) {
  if(!state.plan) {toast('请先选择有效版本。');return;}
  if(targetSystem()!=='harmonyos') {toast('Android 适配知识库和修复器尚未配置，目前仅支持 HarmonyOS。',true);return;}
  if(!state.project||busy())return;
  const user_model=state.modelSource==='custom'?state.userModel:null;
  if(scope==='file') {
    $('result-scope').value='file';
    $('result-granularity').value='api';
  } else {
    $('result-scope').value='global';
    $('result-granularity').value='file';
  }
  const result=await api(`/projects/${state.project.id}/run`,{method:'POST',body:{...versions(),target_system:targetSystem(),scope,path:state.path,consent:true,user_model}});
  state.project=result;
  state.file=null;state.diff=null;state.change=-1;state.revealLine=null;
  renderResults();renderTree();renderReview();controls();
  if(state.path)await openFile(state.path);
  if(result.no_changes)toast(result.job.message);else schedulePoll();
}
async function stopJob() {
  if(!state.project || !activeJob() || state.project.job?.scope!=='all')return;
  $('stop-job').disabled=true;$('stop-job').textContent='正在停止…';
  state.project=await api(`/projects/${state.project.id}/stop`,{method:'POST'});
  renderResults();controls();schedulePoll();
  toast('已请求停止；当前处理中的文件结束后将停止后续检测。');
}
async function review(action) {
  const proposal=state.file?.proposal;
  if(!proposal || fileOperationBlocked())return;
  state.project=await api(`/projects/${state.project.id}/review`,{method:'POST',body:{path:state.path,proposal_id:proposal.id,action}});
  renderTree();renderResults();await openFile(state.path,null,'source');
  toast(action==='accept'?'已更新网页项目副本。请下载后编译验证。':'已拒绝修复，原代码保持不变。');
}
async function clearResultCache(path=null) {
  if(!state.project || (!path&&busy()) || (path&&fileOperationBlocked(path)))return;
  const label=path?'当前文件':'当前项目';
  if(!confirm(`清除${label}的全部检测结果、修复方案和回归测试缓存？源码内容不会被删除或回滚。`))return;
  const query=path?`?path=${encodeURIComponent(path)}`:'';
  state.project=await api(`/projects/${state.project.id}/results${query}`,{method:'DELETE'});
  state.diff=null;state.change=-1;state.revealLine=null;state.dismissedProposal=null;
  renderTree();renderResults();renderReview();controls();
  if(state.path)await openFile(state.path,null,'source');
  toast(`已清除${label}缓存，源码保持不变。`);
}
async function initialize() {
  state.config=await api('/config');
  $('connection').textContent='服务已连接';
  if(state.config.auth_required) { $('login-dialog').showModal();return; }
  updateModelUi();
  [state.projects,state.cases]=await Promise.all([api('/projects'),api('/test-cases')]);
  renderProjectPicker();
  const existing=state.projects.find(project=>project.builtin_case?.id==='builtin-test-cases') || state.projects.find(project=>!project.builtin_case);
  if(existing)await selectProject(existing);
  else await validateVersions();
  controls();
}
for(let level=1;level<=20;level++)$('source-version').add(new Option(`API ${level}`,level));
for(let level=12;level<=20;level++)$('target-version').add(new Option(`API ${level}${[16,17,19].includes(level)?' · 无独立变更':''}`,level));
$('source-version').value='11';$('target-version').value='20';
['source-version','target-version'].forEach(id=>$(id).onchange=validateVersions);
function updateSystemNote() {
  const harmony=targetSystem()==='harmonyos';
  $('system-note').textContent=harmony?'HarmonyOS 兼容性知识库已就绪。':'Android 适配知识库和修复器尚未配置，相关检测操作已禁用。';
  $('system-note').classList.toggle('invalid',!harmony);
}
$('target-system').onchange=()=>{updateSystemNote();controls();renderReview();renderResults();};
updateSystemNote();
$('upload-files').onclick=()=>$('file-input').click();$('upload-folder').onclick=()=>$('folder-input').click();
['file-input','folder-input'].forEach(id=>$(id).onchange=protect(async event=>{try{await uploadFiles([...event.target.files]);}finally{event.target.value='';}}));
const dropzone=$('dropzone');
dropzone.ondragover=event=>{event.preventDefault();if(!busy())dropzone.classList.add('dragging');};
dropzone.ondragleave=()=>dropzone.classList.remove('dragging');
dropzone.ondrop=protect(async event=>{event.preventDefault();dropzone.classList.remove('dragging');if(busy())return;const entries=[...event.dataTransfer.items].map(item=>item.webkitGetAsEntry?.());if(entries.some(item=>item?.isDirectory))throw new Error('拖放文件夹请改用“选择文件夹”，以完整保留目录结构。');await uploadFiles([...event.dataTransfer.files]);});
$('load-example').onclick=protect(()=>importProject('/projects/example'));
$('project-select').onchange=protect(async event=>{const value=event.target.value;if(value==='case:all')await openBuiltinCases();else if(value)await selectProject(await api(`/projects/${value}`));});
$('reload-case').onclick=protect(async()=>{if(state.project?.builtin_case&&!busy()&&confirm('从服务器模板重新载入全部 21 个内置用例？该目录当前会话中的修改和检测结果将重置，普通上传项目不受影响。'))await openBuiltinCases(true);});
$('delete-project').onclick=protect(async()=>{
  if(!state.project||!confirm('删除当前网页项目副本及其检测结果？电脑上的原文件不会被删除。'))return;
  await api(`/projects/${state.project.id}`,{method:'DELETE'});location.reload();
});
$('run-all').onclick=protect(()=>run('all'));$('run-file').onclick=protect(()=>run('file'));$('regenerate').onclick=protect(()=>run('file'));
$('stop-job').onclick=protect(stopJob);
$('accept').onclick=protect(()=>review('accept'));$('reject').onclick=protect(()=>review('reject'));
$('dismiss-review').onclick=()=>{if(state.file?.proposal){state.dismissedProposal=state.file.proposal.id;renderReview();}};
$('file-search').oninput=renderTree;$('result-granularity').onchange=renderResults;$('result-scope').onchange=renderResults;$('result-filter').onchange=renderResults;
$('source-count').onclick=showGlobalFiles;
$('view-source').onclick=()=>{state.view='source';renderCode(null);};
$('view-diff').onclick=()=>{state.view='diff';renderCode(null);if(state.change>=0)jumpChange(0);};
$('edit-code').onclick=startEditing;$('cancel-edit').onclick=cancelEditing;$('save-edit').onclick=saveEditing;
$('clear-project-cache').onclick=protect(()=>clearResultCache());
$('clear-file-cache').onclick=protect(()=>clearResultCache(state.path));
$('previous-change').onclick=()=>jumpChange(-1);$('next-change').onclick=()=>jumpChange(1);
const editorResize=new ResizeObserver(entries=>{
  if(state.view!=='diff' || !state.diff)return;
  if((entries[0].contentRect.width>=560)!==state.split) {
    renderCode();
    if(state.revealLine===null && state.change>=0)scrollEditorTo($('editor-content').querySelector(`[data-change="${state.change}"]`));
  }
});
editorResize.observe($('editor-content'));
addEventListener('beforeunload',event=>{if(editingDirty()){event.preventDefault();event.returnValue='';}});
async function downloadArtifact(kind) {
  if(!state.project)return;
  const response=await fetch(`/api/projects/${state.project.id}/${kind}`);
  if(!response.ok)throw new Error((await response.json()).detail||'下载失败');
  const url=URL.createObjectURL(await response.blob());const a=document.createElement('a');a.href=url;a.download=kind==='download'?'ApiPilot-project.zip':'ApiPilot-report.xlsx';a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
}
$('download').onclick=protect(()=>downloadArtifact('download'));$('export-report').onclick=protect(()=>downloadArtifact('report.xlsx'));
$('download-file').onclick=protect(async()=>{
  if(!state.project||!state.path)return;
  const response=await fetch(`/api/projects/${state.project.id}/download-file?path=${encodeURIComponent(state.path)}`);
  if(!response.ok)throw new Error((await response.json()).detail||'单文件下载失败');
  const url=URL.createObjectURL(await response.blob());const a=document.createElement('a');a.href=url;a.download=state.path.split('/').pop();a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
});
$('model-config-button').onclick=openModelDialog;
$('close-model').onclick=closeModelDialog;
$('model-dialog').addEventListener('cancel',event=>{event.preventDefault();closeModelDialog();});
$('model-source').onchange=updateModelForm;
$('model-provider').onchange=()=>populateModelNames();
$('clear-user-model').onclick=()=>{state.modelSource='system';state.userModel=null;closeModelDialog();updateModelUi();toast('已恢复使用系统模型。');};
$('model-form').onsubmit=event=>{
  event.preventDefault();$('model-error').textContent='';
  if($('model-source').value==='system') {state.modelSource='system';state.userModel=null;closeModelDialog();updateModelUi();toast('已切换为系统模型。');return;}
  const api_key=$('model-api-key').value.trim();
  if(!api_key) {$('model-error').textContent='请输入 API Key；出于安全考虑，重新打开配置时需要再次输入。';$('model-api-key').focus();return;}
  state.modelSource='custom';state.userModel={provider:$('model-provider').value,model:$('model-name').value,api_key};
  closeModelDialog();updateModelUi();toast('自定义模型仅在当前页面内存中生效。');
};
$('help-button').onclick=()=>$('help-dialog').showModal();$('close-help').onclick=()=>$('help-dialog').close();
$('login-dialog').addEventListener('cancel',event=>event.preventDefault());
$('login-form').onsubmit=async event=>{event.preventDefault();try{await api('/login',{method:'POST',body:{token:$('access-token').value}});$('access-token').value='';$('login-dialog').close();await initialize();}catch(error){$('login-error').textContent=error.message;}};
initialize().catch(error=>{$('connection').textContent='连接失败';toast(error.message,true);});
