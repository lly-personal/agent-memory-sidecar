async (win) => {
 const d=win.document,root=d.querySelector('article'),source=JSON.parse(root.querySelector('[type="application/json"]').textContent);
 const checks=[],ok=(name,value)=>{if(!value)throw Error(name);checks.push(name);};
 const click=s=>{const el=root.querySelector(s);if(!el)throw Error('missing '+s);el.click();};
 const bySelect=(kind,id,scope=root)=>[...scope.querySelectorAll('[data-select-kind]')].find(el=>el.dataset.selectKind===kind&&el.dataset.selectId===id);
 const frame=()=>new Promise(r=>win.requestAnimationFrame(r));
 const saves=[],messages=[];
 win.openai={setWidgetState:v=>{saves.push(v);},sendFollowUpMessage:async v=>messages.push(v)};

 ok('overview names target goal',root.querySelector('h1').textContent===source.project_map.title&&root.textContent.includes(source.project_map.goal));

 const relations=source.project_map.edges.filter(e=>e.kind!=='contains');
 const relDrawer=root.querySelector('details[data-drawer="relations"]');
 ok('relations drawer exists',Boolean(relDrawer));
 relDrawer.open=true;
 ok('collapsed overview preserves descendant relations',relations.every(e=>[...relDrawer.querySelectorAll('[data-select-kind="edge"]')].some(b=>b.dataset.selectId===e.id)));
 relDrawer.open=false;

 // 1. Overview continuation binds project:<key> and default displayed journey.
 click('[data-action="discuss"]');await frame();
 ok('overview resolves project rather than synthetic node',messages.at(-1).prompt.includes('project:'+source.project_key));
 if(source.project_map.journeys.length){
  const visible=root.querySelector('[data-visible-journey]').dataset.visibleJourney;
  ok('default displayed journey enters continuation',messages.at(-1).prompt.includes('路径 '+visible));
  const journey=source.project_map.journeys.find(j=>j.id===visible);
  const stepsText=root.querySelector('.sm-steps').textContent;
  const entryNode=source.project_map.nodes.find(n=>n.id===journey.entry);
  ok('entry behavior is visible before the first handoff',stepsText.includes(entryNode.label));
  ok('normal path explains source-backed consequences',journey.edge_ids.every(id=>{
   const edge=source.project_map.edges.find(e=>e.id===id);
   return stepsText.includes(edge.label);
  }));
 }

 // 2. Unrelated relation selection clears continuation journey_id (no invalid object+journey pair).
 const initialJourney=source.project_map.journeys[0];
 if(initialJourney){
  const pathEdges=new Set(initialJourney.edge_ids);
  const pathNodes=new Set([initialJourney.entry,...source.project_map.edges.filter(e=>pathEdges.has(e.id)).map(e=>e.target)]);
  for(;;){
   let added=false;
   for(const e of source.project_map.edges){
    const k=e.kind||'handoff';
    if(((k==='contains'||k==='constrains')&&pathNodes.has(e.target))||(k==='depends_on'&&pathNodes.has(e.source))){
     if(!pathEdges.has(e.id)){pathEdges.add(e.id);added=true;}
     if(!pathNodes.has(e.source)){pathNodes.add(e.source);added=true;}
     if(!pathNodes.has(e.target)){pathNodes.add(e.target);added=true;}
    }
   }
   if(!added)break;
  }
  const outside=relations.find(e=>!pathEdges.has(e.id));
  if(outside){
   const evDrawer=root.querySelector('details[data-drawer="evidence"]');
   evDrawer.open=true;
   messages.length=0;
   const outBtn=bySelect('edge',outside.id,evDrawer);
   ok('unrelated relation button exists in evidence drawer',Boolean(outBtn));
   outBtn.click();
   ok('unrelated relation clears continuation journey in modelContent',saves.at(-1).modelContent.journey_id===null);
   click('[data-action="discuss"]');await frame();
   ok('unrelated relation clears continuation journey in prompt',messages.at(-1).prompt.includes('对象 edge:'+outside.id)&&messages.at(-1).prompt.includes('路径 未选择'));
   click('[data-action="reset"]');
   evDrawer.open=false;
  }
 }

 // 3. Focus preservation, zero-redraw echo, and foreign-report rejection.
 const firstNodeBtn=root.querySelector('[data-section="modules"] [data-select-kind="node"]');
 ok('module button exists',Boolean(firstNodeBtn));
 firstNodeBtn.focus();
 firstNodeBtn.click();
 ok('navigation binds same report',saves.at(-1).modelContent.report_hash===source.report_hash);
 ok('selection preserves keyboard focus inside root',root.contains(d.activeElement)&&d.activeElement.dataset.selectId===firstNodeBtn.dataset.selectId);
 const snapshot=saves.at(-1),focused=d.activeElement;
 let mutations=0;
 const observer=new win.MutationObserver(ms=>mutations+=ms.length);
 observer.observe(root,{subtree:true,childList:true});
 win.dispatchEvent(new win.CustomEvent('openai:set_globals',{detail:{globals:{widgetState:snapshot}}}));
 await frame();observer.disconnect();
 ok('same snapshot causes zero redraws',mutations===0);
 ok('same snapshot preserves focused element',d.activeElement===focused&&focused.isConnected);

 const changed=structuredClone(snapshot);
 changed.modelContent.report_hash='other';
 changed.privateContent.state.kind='project';
 changed.privateContent.state.id=source.project_key;
 win.dispatchEvent(new win.CustomEvent('openai:set_globals',{detail:{globals:{widgetState:changed}}}));
 ok('other report state ignored',root.querySelector('[data-section="modules"] [aria-pressed="true"]').dataset.selectId===snapshot.modelContent.object_id);

 // 4. Discussion contract and failure identity preservation.
 messages.length=0;
 click('[data-action="discuss"]');await frame();
 ok('discussion binds report object and no authority',messages.length===1&&messages[0].prompt.includes(source.report_hash)&&messages[0].prompt.includes('不要重跑普查')&&messages[0].prompt.includes('不要将本次讨论视为写入授权'));
 ok('no unsupported scroll option assumed',!Object.hasOwn(messages[0],'scrollToBottom'));
 win.openai.sendFollowUpMessage=async()=>{throw Error('unavailable');};
 click('[data-action="discuss"]');await frame();
 ok('failed discussion preserves exact identity',root.querySelector('.sm-status').textContent.includes(source.report_hash)&&root.querySelector('.sm-copy-box').textContent.includes(source.report_hash));

 // 5. Restore valid state after reset.
 click('[data-action="reset"]');
 ok('reset returns to project scope',saves.at(-1).modelContent.object_kind==='project');
 win.dispatchEvent(new win.CustomEvent('openai:set_globals',{detail:{globals:{widgetState:snapshot}}}));
 ok('changed valid snapshot restores selection',root.querySelector('[data-section="modules"] [aria-pressed="true"]').dataset.selectId===snapshot.modelContent.object_id);
 click('[data-action="reset"]');

 // 6. Nested advice: all descendants reachable, <details> stays open on child click, parent orientation kept.
 if(source.advice.length){
  for(const adv of source.advice){
   ok('advice control reachable for '+adv.card_id,Boolean(bySelect('advice',adv.card_id)));
  }
  const childAdv=source.advice.find(a=>a.parent_card_id);
  if(childAdv){
   const rootCard=root.querySelector('.sm-advice details');
   rootCard.open=true;
   bySelect('advice',childAdv.card_id).click();
   ok('child advice click preserves open advice details',root.querySelector('.sm-advice details').open===true);
   ok('advice retains cost and counterexample',root.textContent.includes('代价：')&&root.textContent.includes('保留或删除的条件：'));
   ok('layered advice retains parent breadcrumb',Boolean(bySelect('advice',childAdv.parent_card_id,root.querySelector('.sm-focus'))));
   click('[data-action="reset"]');
  }
 }

 // 7. Viewport fit.
 const bound=win.document.documentElement;
 ok('content fits viewport',bound.scrollWidth<=win.innerWidth+1);
 return {checks,source:source.project_key,report:source.report_hash,echoMutations:mutations,hostChatScroll:'not_observed'};
}
