const $ = selector => document.querySelector(selector);
const el = (tag, props = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class" || key === "aria-label" || key === "aria-current") node.setAttribute(key, value);
    else node[key] = value;
  }
  node.append(...children.flat().filter(value => value !== null && value !== undefined));
  return node;
};
const replace = (node,...children) => node.replaceChildren(...children.filter(child => child !== null && child !== undefined));
const button = (label, onclick, attrs = {}) => el("button", {type: "button", onclick, ...attrs}, label);
const fields = {title:"标题",description:"描述",bullets:"核心卖点",tags:"标签",seo_title:"SEO 标题",seo_description:"SEO 描述",
  category_id:"类目 ID",category_path:"类目",category_source:"类目来源",item_specifics:"商品属性",brand:"品牌",price:"零售价",
  sku:"卖家 SKU",quantity:"库存",gtin:"商品条码",size:"尺寸",color:"颜色",shipping:"履约",
  condition:"成色",photo_urls:"图片链接",compliance:"资质",eligibility:"商品资格"};
const paths = {
  comment:"M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.4 8.4 0 0 1 3.8-.9h.5a8.5 8.5 0 0 1 8 8z",
  settings:"M4 7h16M4 17h16M9 4v6m6 4v6",
  more:"M5 12h.01M12 12h.01M19 12h.01",
  check:"m5 12 4 4L19 6",close:"m6 6 12 12M18 6 6 18",
  alert:"M12 8v4m0 4h.01M10.3 4.5l-7.6 13A2 2 0 0 0 4.4 20h15.2a2 2 0 0 0 1.7-2.5l-7.6-13a2 2 0 0 0-3.4 0z",
};
function symbol(name) {
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 24 24");
  svg.setAttribute("aria-hidden","true");
  const path=document.createElementNS(svg.namespaceURI,"path");
  path.setAttribute("d",paths[name]);
  svg.append(path);
  return svg;
}
function icon(name,label,onclick,attrs={}) {
  const control=button("",onclick,{class:"icon-button",title:label,"aria-label":label,...attrs});
  control.append(symbol(name));
  return control;
}
const confirmed = item => item.status==="approved" && item.approved===item.revision;
const states = {
  working:["处理中","queued","generating","images","revising"],
  review:["待审批","review"], approved:["已确认","approved"], error:["失败","error"],
};
const languageLabels = {"en-US":"英语（美国）","es-US":"西班牙语（美国）"};
const labels = {hero:"生成主图",lifestyle:"生成场景图"};
const state = {run:null,item:null,platform:null,language:null,editing:null,detailKey:"",outputKey:"",busy:false,originalsOpen:new Set()};
const view = () => new URLSearchParams(location.hash.slice(1));
const active = () => state.run?.items.find(item => item.key === state.item);
const languages = () => state.run.settings.languages || [state.run.settings.language];
const draftFor = item => state.language === languages()[0] ? item.drafts[state.platform] : item.localized?.[state.language]?.[state.platform];
const photosFor = item => {
  const byId = Object.fromEntries([...item.source.images,...item.media.generated].map(photo => [photo.id,photo]));
  return item.visible_images.map(id => byId[id]).filter(photo => photo && (!photo.language || photo.language === state.language));
};
const resultView = () => view().get("view") === "results";
const version = () => active().revision;
const api = async (path, options = {}) => {
  const reply = await fetch(path, {...options, cache:"no-store",headers:{"X-Listing-Workbench":"1",...(options.body ? {"Content-Type":"application/json"} : {})}});
  if (!reply.ok) throw new Error((await reply.json()).error || reply.statusText);
  return reply;
};
const base = () => "/api/runs/" + state.run.id;
const notify = message => {
  $("#notice").hidden = !message;
  $("#notice").textContent = message || "";
};
function select(node, values, chosen) {
  const signature = JSON.stringify(values);
  if (node.dataset.options !== signature) {
    node.replaceChildren(...values.map(([value, label]) => el("option",{value},label)));
    node.dataset.options = signature;
  }
  if (chosen) node.value = chosen;
}
function navigate(run, results = false) {
  if (state.editing) {notify("请先保存或取消正在编辑的字段。");return;}
  const params = new URLSearchParams();
  if (run) params.set("run",run);
  if (results) params.set("view","results");
  location.hash = params.toString();
}
async function action(name, payload, item = state.item) {
  const revision = payload.revision ?? version();
  await api(`${base()}/${item}/${name}`,{method:"POST",body:JSON.stringify({revision,...payload})});
  state.detailKey = "";
  state.outputKey = "";
}
async function perform(work, message = "") {
  try {
    notify("");
    await work();
    if (message) notify(message);
    await poll();
  } catch (error) {
    notify(error.message);
  }
}
function chooseItem(key) {
  if (state.editing) {
    notify("请先保存或取消正在编辑的字段。");
    return;
  }
  state.item = key;
  render();
}
async function approveGroup(items) {
  const revisions=Object.fromEntries(items.map(item=>[item.key,item.revision]));
  const result=await (await api(base()+"/approve",{method:"POST",body:JSON.stringify({revisions})})).json();
  state.detailKey="";
  state.outputKey="";
  return result.approved;
}
function renderSidebar() {
  const root = $("#products");
  const signature = JSON.stringify(state.run.items.map(i => [i.key,i.status,i.key===state.item]));
  if (signature === root.dataset.signature && root.dataset.run === state.run.id) return;
  root.dataset.signature = signature;
  root.dataset.run = state.run.id;
  root.replaceChildren(...Object.entries(states).map(([tone,[label,...statuses]]) => {
    const items = state.run.items.filter(item => statuses.includes(item.status));
    return el("section",{class:"group "+tone},el("h2",{},label,el("span",{},String(items.length))),
      tone==="review" && items.length ? button("全部确认",()=>perform(async()=>{
        const count=await approveGroup(items);
        notify("已确认 "+count+" 款");
      }),{class:"approve-all"}) : null,
      ...items.map(item => button(item.source.name,() => chooseItem(item.key),
        {"aria-current":item.key===state.item ? "true" : "false",title:item.source.id})));
  }));
}
function wrapText(value) {
  return Array.isArray(value) ? el("ul",{},...value.map(line => el("li",{},line))) : el("p",{},value || "—");
}
function fieldString(value,field) {
  if (field==="item_specifics" && Array.isArray(value)) return value.map(entry=>entry.name+": "+entry.value).join("\n");
  return Array.isArray(value) ? value.join("\n") : String(value ?? "");
}
function fieldInput(value,field,raw) {
  if (field==="item_specifics") return raw.split("\n").filter(line=>line.trim()).map(line=>{
    const [name,...parts]=line.split(/[:：]/);
    if (!name.trim() || !parts.join(":").trim()) throw new Error("每行填写一项，格式为 名称: 值。");
    return {name:name.trim(),value:parts.join(":").trim()};
  });
  return Array.isArray(value) ? raw.split("\n").map(line=>line.trim()).filter(Boolean) : raw.trim();
}
function editValue(container,item,descriptor) {
  if (state.editing) return;
  const {field,value,fact,variant,label}=descriptor;
  const context={revision:item.revision,platform:state.platform,language:state.language};
  state.editing={...context,item:item.key};
  const multiline=["description","bullets","tags","item_specifics","photo_urls","seo_description"].includes(field);
  const original=fieldString(value,field);
  const input=el(multiline ? "textarea" : "input",{"aria-label":label,value:original,
    placeholder:field==="item_specifics" ? "每行一条，名称: 值" : ""});
  const finish=()=>{state.editing=null;state.detailKey="";state.outputKey="";render();};
  let saving=false;
  const save=async()=>{
    if (saving) return;
    if (input.value.trim()===original.trim()) { finish(); return; }
    saving=true;
    try {
      const next=fieldInput(value,field,input.value);
      await action(fact ? "seller-field" : "edit",fact ? {...context,field,variant,value:next} :
        {...context,fields:{[field]:next}},item.key);
      state.editing=null;
      await poll();
      render();
    } catch (error) {
      notify(error.message);
      input.focus();
    } finally {saving=false;}
  };
  input.onkeydown=event=>{
    if (event.key==="Escape") {event.preventDefault();finish();}
    if (event.key==="Enter" && (!multiline || event.metaKey || event.ctrlKey)) {event.preventDefault();save();}
  };
  const ok=icon("check","保存"+label,save);
  const cancel=icon("close","取消修改",finish);
  container.replaceChildren(el("div",{class:"inline-editor"},input,el("div",{class:"field-tools"},ok,cancel)));
  input.focus();
}
function fieldControl(item,descriptor,{compact=false}={}) {
  const {field,value,label,fact,variant,readOnly=false,display}=descriptor;
  const body=el("div",{class:"field-control"+(compact?" cell-field":"")});
  const printed=display ?? (field==="item_specifics" ? fieldString(value,field) : value);
  const edit=readOnly ? el("span",{class:"field-static"},printed || "—") :
    button("",()=>editValue(body,item,descriptor),{class:"field-value","aria-label":"修改"+label,title:field==="price" && state.platform==="ebay" ? "填写零售原价，导出时取 95%" : "点击修改"+label});
  if (!readOnly) edit.append(wrapText(printed));
  const comment=compact ? null : icon("comment","评论"+label,()=>{
    if (state.editing) {notify("请先保存或取消正在编辑的字段。");return;}
    const selection=document.getSelection();
    const anchor=selection?.anchorNode && body.contains(selection.anchorNode) && body.contains(selection.focusNode) ? selection.toString() : "";
    if (fact || readOnly) noteComment(item,label,{variant});
    else copyComment(item,field,anchor);
  });
  body.append(edit);
  if (comment) body.append(comment);
  return body;
}
function copyField(item,draft,field) {
  return el("section",{class:"copy-field"},el("h3",{},fields[field]),
    fieldControl(item,{field,value:draft[field],label:fields[field]}));
}
function sellerValue(item,field,variant) {
  const source=item.seller || {};
  const record=variant==null ? source : source.variants?.[variant] || {};
  if (field==="price") {
    const currency=state.run.currencies?.[state.platform] || "USD";
    return record.prices?.[currency] || (currency==="USD" ? record.retail_usd : "") || "";
  }
  if (field==="photo_urls") return (source.photo_urls || []).join("\n");
  return record[field] || "";
}
function sellerField(item,field) {
  return el("section",{class:"copy-field"},el("h3",{},fields[field]),
    fieldControl(item,{field,value:sellerValue(item,field,null),label:fields[field],fact:true,variant:null}));
}
function openDialog(title, body, submit, label, mini=false) {
  $("#dialog-title").textContent=title;
  $("#dialog-body").replaceChildren(body);
  const dialog=$("#editor");
  dialog.classList.toggle("mini-comment",mini);
  const control=button(label,() => perform(async () => {
    control.disabled=true;
    try { await submit(); dialog.close(); }
    finally { control.disabled=false; }
  }),{class:"primary"});
  $("#dialog-actions").replaceChildren(...(mini ? [control] : [button("取消",() => dialog.close()),control]));
  dialog.showModal();
}
function feedbackInput() {
  return el("textarea",{"aria-label":"评论",placeholder:"写下你的意见",maxLength:2000});
}
function rememberInput() {
  const input=el("input",{type:"checkbox"});
  return [input,el("label",{class:"check"},input,"以后也这样")];
}
function noteComment(item,label,extra={}) {
  const feedback=feedbackInput();
  const context={revision:item.revision,platform:state.platform,language:state.language};
  openDialog(label,feedback,()=>action("note",{...context,field:label,feedback:feedback.value,...extra},item.key),"发送",true);
}
function copyComment(item,field,selection) {
  const feedback=feedbackInput();
  const [remember,rememberLabel]=rememberInput();
  const context={revision:item.revision,platform:state.platform,language:state.language};
  openDialog(fields[field],el("div",{},selection ? el("blockquote",{},selection) : null,feedback,rememberLabel),
    () => action("revise",{...context,field,feedback:feedback.value,selection,remember:remember.checked},item.key),"发送",true);
}
function imageDialog(item,photo) {
  const feedback=feedbackInput();
  const [remember,rememberLabel]=rememberInput();
  const context={revision:item.revision,language:state.language};
  const img=el("img",{src:photo.preview,alt:photoLabel(photo),draggable:false});
  const marker=el("span",{class:"marker",hidden:true});
  const stage=el("div",{class:"image-stage"},img,marker);
  let start,region;
  const point=event => {
    const rect=img.getBoundingClientRect();
    return [(event.clientX-rect.x)/rect.width,(event.clientY-rect.y)/rect.height].map(n => Math.max(0,Math.min(1,n)));
  };
  const draw=event => {
    if (!start) return;
    const [x,y]=point(event);
    region=[Math.min(x,start[0]),Math.min(y,start[1]),Math.abs(x-start[0]),Math.abs(y-start[1])];
    ["left","top","width","height"].forEach((key,index) => marker.style[key]=(region[index]*100)+"%");
    marker.hidden=false;
  };
  stage.onpointerdown=event => { stage.setPointerCapture(event.pointerId); start=point(event); draw(event); };
  stage.onpointermove=draw;
  stage.onpointerup=event => { draw(event); start=null; };
  const local=photo.preview?.startsWith("/api/media/");
  if (!local) {noteComment(item,photoLabel(photo),{asset:photo.id});return;}
  openDialog(photoLabel(photo),el("div",{class:"photo-dialog"},stage,
    el("p",{class:"muted"},"可框选图片区域。"),
    local ? feedback : null,local ? rememberLabel : null),
  () => local ? action("images",{...context,role:photo.role || "lifestyle",image:photo.id,region,feedback:feedback.value,remember:remember.checked},item.key) : Promise.resolve(),
  "发送",true);
}
function photoLabel(photo) {
  return photo.marketing ? "营销图 · 有文字" : photo.kind === "original" ? "原图" : labels[photo.role] || (photo.role?.startsWith("scene-") ? "场景图 "+photo.role.slice(6) : "生成图");
}
function imageAction(item,photo,name) {
  return perform(() => action("media",{revision:item.revision,image:photo.id,action:name,language:state.language},item.key));
}
function captionDialog(item,photo) {
  const caption=el("input",{"aria-label":"图片卖点",placeholder:"输入有原始资料支持的简短卖点",maxLength:120});
  const context={revision:item.revision,language:state.language};
  openDialog("添加营销文字",el("div",{},caption,el("p",{class:"muted"},"文字放在图片下方，随平台包下载。")),
    () => action("media",{...context,image:photo.id,action:"caption",caption:caption.value},item.key),"生成营销版");
}
function sceneCountDialog(item,photos) {
  const present=photos.filter(p=>p.role?.startsWith("scene-") && !p.marketing).length;
  const preferred=state.run.settings.image_count ?? 3;
  const count=el("input",{type:"number",min:"0",step:"1",value:String(present || preferred),"aria-label":"场景图张数"});
  const feedback=el("textarea",{"aria-label":"新增场景要求",placeholder:"可选，说明新增场景的风格或用途",maxLength:2000});
  const body=el("div",{},el("label",{},"场景图张数",count),
    el("p",{class:"muted"},"增加时补图，减少时保留当前排序靠前的图。"),feedback);
  const context={revision:item.revision,language:state.language};
  openDialog("调整场景图数量",body,() => {
    const value=count.valueAsNumber;
    if (!Number.isSafeInteger(value) || value<0) throw new Error("请输入非负整数。");
    return action("images",{...context,role:"scenes",count:value,feedback:feedback.value},item.key);
  },"应用数量");
}
function renderPhotos(item) {
  const photos=photosFor(item);
  const first=photos.find(p => !p.marketing);
  const shown=photos.filter(p => p.preview);
  const generated=shown.filter(p => p.kind === "generated");
  const originals=shown.filter(p => p.kind !== "generated");
  const gallery=(images, className) => el("div",{class:"gallery "+className},...images.map(photo => {
    const badge=photoLabel(photo)+(photo.id===first?.id ? " · 主图" : "");
    const subtitle=photo.kind === "generated" && !photo.marketing ? (photo.reviewed ? "外观已核对" : "外观待核对") : "";
    const menu=el("details",{class:"photo-menu"},el("summary",{title:"图片选项","aria-label":"图片选项"},symbol("more")),el("div",{},
      ...(!photo.marketing ? [["设为主图","primary"],["前移","earlier"],["后移","later"]].map(([name,key]) => button(name,() => imageAction(item,photo,key))) : []),
      photo.kind==="generated" && !photo.marketing && !photo.reviewed ? button("已对照原图",() => imageAction(item,photo,"review")) : null,
      !photo.marketing && photo.preview.startsWith("/api/media/") ? button("加营销文字",() => captionDialog(item,photo)) : null,
      button("移除",() => imageAction(item,photo,"remove"))));
    const preview=button("",() => openDialog(badge,el("img",{class:"photo-large",src:photo.preview,alt:badge}),
      () => Promise.resolve(),"关闭"),{class:"photo","aria-label":badge,title:badge});
    preview.append(el("img",{src:photo.preview,alt:photoLabel(photo),loading:"lazy"}));
    return el("figure",{},preview,el("figcaption",{},el("div",{},el("strong",{},badge),el("small",{},subtitle)),el("div",{class:"field-tools"},icon("comment","评论"+badge,()=>imageDialog(item,photo)),menu)));
  }));
  const key=state.run.id+"/"+item.key;
  const sourcePanel=originals.length ? el("details",{class:"original-photos",open:state.originalsOpen.has(key),
    ontoggle:event => event.currentTarget.open ? state.originalsOpen.add(key) : state.originalsOpen.delete(key)},
    el("summary",{},"商品原图 · "+originals.length+" 张"),gallery(originals,"original-gallery")) : null;
  return el("section",{class:"pictures"},el("div",{class:"section-label"},el("h2",{},"生成图片"),
      icon("settings","场景图数量",() => sceneCountDialog(item,photos),{disabled:!item.drafts[state.platform] && !draftFor(item)})),
    generated.length ? gallery(generated,"generated-gallery") : el("p",{class:"muted"},"暂无生成图。"),
    sourcePanel);
}
function renderComments(item) {
  const jobs=(item.comments || []).filter(job => job.kind==="image" || (job.language===state.language && job.platform===state.platform));
  if (!jobs.length) return null;
  return el("details",{class:"comments details"},el("summary",{},"评论记录 · "+jobs.length),...jobs.slice().reverse().map(job => {
    const status={pending:"修改中 · 等待 Agent 处理",applied:"已应用",failed:"失败",suggested:"有可比较版本",dismissed:"已保留当前版本",noted:"待核对"}[job.status];
    const controls=el("div",{class:"actions"});
    const invoke=type => perform(() => action("comment",{id:job.id,action:type,revision:item.revision},item.key));
    if (job.status==="failed") controls.append(button("重试",() => invoke("retry")));
    if (job.status==="suggested") controls.append(button("采用建议",() => invoke("apply")),button("保留当前版本",() => invoke("dismiss")));
    const photo=job.origin?.id && [...item.source.images,...item.media.generated].find(p => p.id===job.origin.id);
    const compare = job.kind==="image" && job.result && ["applied","suggested"].includes(job.status) ?
      el("div",{class:"compare"},photo?.preview ? el("img",{src:photo.preview,alt:"评论时的图片",loading:"lazy"}) : null,
        ...job.result.map(p=>el("img",{src:p.preview,alt:"修改后的图片",loading:"lazy"}))) :
      job.status==="suggested" ? el("div",{class:"compare"},el("div",{},el("strong",{},"当前版本"),wrapText(draftFor(item)?.[job.field])),
        el("div",{},el("strong",{},"Agent 建议"),wrapText(job.result?.[job.field]))) : null;
    return el("div",{class:"comment"},el("div",{class:"comment-meta"},fields[job.field] || job.field || "图片",el("span",{},status)),el("p",{},job.feedback || "生成图片"),
      job.selection ? el("blockquote",{},job.selection) : null,job.error ? el("p",{class:"error-text"},job.error) : null,compare,controls);
  }));
}
function renderDetail() {
  const item=active();
  const root=$("#detail");
  if (!item || state.editing) return;
  const signature=JSON.stringify([state.run.id,state.platform,state.language,item.key,item.revision,item.status,item.comments?.map(c=>[c.id,c.status])]);
  if (state.detailKey===signature) return;
  state.detailKey=signature;
  const draft=draftFor(item);
  const status=Object.values(states).find(([, ...statuses]) => statuses.includes(item.status))?.[0] || item.status;
  const controls=el("div",{class:"actions"},
    item.history_count&&["review","approved"].includes(item.status) ? button("撤销上一变更",() => perform(() => action("restore",{revision:item.revision},item.key))) : null,
    item.status==="review" && draft ? button("确认当前版本",() => perform(() => action("approve",{revision:item.revision},item.key))) : null,
    item.status==="error" ? button("重试生成",() => perform(() => action("retry",{revision:item.revision},item.key))) : null);
  replace(root,el("div",{class:"detail-head"},el("div",{},el("p",{class:"eyebrow"},status+" · "+item.source.id),el("h2",{},item.source.name)),controls),
    item.error ? el("p",{class:"error-text"},item.error) : null,renderPhotos(item),
    draft ? el("section",{class:"copy"},el("h2",{},"上品文案"),
      ...["title","description","bullets"].map(field => copyField(item,draft,field)),
      el("details",{class:"details"},el("summary",{},"类目、属性和 SEO"),
        ...["category_id","category_path","category_source","item_specifics","tags","seo_title","seo_description"].map(field => copyField(item,draft,field))),
      el("details",{class:"details"},el("summary",{},"售价和卖家资料"),
        ...["price","sku","quantity","condition","photo_urls","brand","color","size","gtin","shipping","eligibility","compliance"].map(field=>sellerField(item,field)))) :
      el("p",{class:"muted"},"此平台和语言的草稿尚未保存。"),
    renderComments(item));
}
async function download(scope) {
  if (state.editing) throw new Error("请先保存或取消正在编辑的字段。");
  const platform=state.platform;
  const language=state.language;
  const run=state.run.id;
  const payload=scope==="all" ? {} : {platform,language};
  const file=scope==="current" ? $("#seller-template")?.files[0] : null;
  const mapping=scope==="current" ? $("#mapping")?.value.trim() : "";
  if (mapping && !file) throw new Error("请先选择卖家模板。");
  if (file) {
    if (file.size>4194304) throw new Error("模板须小于 4 MiB。");
    const bytes=new Uint8Array(await file.arrayBuffer());
    let chars="";
    for (const byte of bytes) chars+=String.fromCharCode(byte);
    payload.template=btoa(chars);
    payload.template_name=file.name;
    if (mapping) {
      try { payload.bindings=JSON.parse(mapping); }
      catch { throw new Error("字段映射需要是有效的 JSON。"); }
    }
  }
  const reply=await api("/api/runs/"+run+"/export",{method:"POST",body:JSON.stringify(payload)});
  const url=URL.createObjectURL(await reply.blob());
  const anchor=el("a",{href:url,download:`listing-${run}-${scope==="all" ? "all" : platform+"-"+language}.zip`});
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url),5000);
}
const draftColumns={
  Title:"title",Name:"title",Description:"description","Product category":"category_id","Category ID":"category_id",
  Categories:"category_path",Tags:"tags","SEO title":"seo_title","SEO description":"seo_description",
  "Item Specifics":"item_specifics","Product attributes":"item_specifics",
};
const sellerColumns={
  Vendor:"brand",Brand:"brand",SKU:"sku","Regular price":"price",Price:"price","Retail price":"price",
  Stock:"quantity","Stock quantity":"quantity",Condition:"condition","Product ID (GTIN)":"gtin",Color:"color",Size:"size",
  Fulfillment:"shipping",Compliance:"compliance","Listing eligibility":"eligibility",
  "Image URLs":"photo_urls","Product image URL":"photo_urls",Images:"photo_urls",
};
function tableCell(item,ref,headers,row,index) {
  const header=headers[index];
  const value=row[index];
  const variant=ref.variant;
  const draft=draftFor(item);
  const draftField=draftColumns[header];
  const primaryOnly=draftField && ref.kind==="variant" && !value;
  if (draftField && ref.kind!=="image" && !primaryOnly && draft) {
    return fieldControl(item,{field:draftField,label:fields[draftField],value:draft[draftField]},{compact:true});
  }
  const attribute=/^(Option[12]) value$/.exec(header);
  const option=attribute ? row[headers.indexOf(attribute[1]+" name")]?.toLowerCase() :
    /^Attribute [12] value\(s\)$/.test(header) ? row[headers.indexOf(header.replace("value(s)","name"))]?.toLowerCase() : "";
  const sellerField=sellerColumns[header] || (["color","size"].includes(option) && variant!=null ? option : null);
  if (sellerField && (ref.kind!=="image" || sellerField==="photo_urls")) {
    const variantField=["sku","price","quantity","gtin","color","size"].includes(sellerField) ? variant : null;
    return fieldControl(item,{field:sellerField,label:fields[sellerField],value:sellerValue(item,sellerField,variantField),
      display:value,fact:true,variant:variantField},{compact:true});
  }
  return fieldControl(item,{field:header,label:header,value,readOnly:true,variant},{compact:true});
}
function resultTable(data) {
  const rows=data.rows.map((row,index)=>[row,data.row_refs[index]]);
  const rendered=[];
  for (const [row,ref] of rows) {
    if (rendered.length===100) break;
    const item=state.run.items.find(i=>i.key===ref.item);
    const status=confirmed(item) ? "已确认" : item.status==="review" ? "待审批" : "处理中";
    const actions=ref.kind==="product" && item.status==="review" ?
      icon("check","确认 "+item.source.id,()=>perform(()=>action("approve",{revision:item.revision},item.key),"已确认")) : null;
    rendered.push(el("tr",{},el("td",{},el("div",{class:"cell-state"},status,actions)),
      ...data.headers.map((_,index)=>el("td",{},tableCell(item,ref,data.headers,row,index)))));
  }
  return el("table",{},el("thead",{},el("tr",{},el("th",{scope:"col"},"状态"),
    ...data.headers.map(header=>el("th",{scope:"col"},header)))),el("tbody",{},...rendered));
}
function issuePanel(data) {
  const allProducts=new Set(data.checks.map(row=>row.product_id)).size;
  const groups=data.issue_groups || [];
  return el("details",{class:"issue-panel",open:true},
    el("summary",{},symbol("alert"),"缺项与格式依据",groups.length ? el("span",{class:"issue-count"},String(groups.length)) : null),
    groups.length ? el("ul",{},...groups.map(issue=>{
      const full=issue.products.length===allProducts;
      const affected=full ? issue.products.length+" 款" : issue.products.length===1 ? issue.products[0] : issue.products.length+" 款";
      return el("li",{},el("span",{class:"issue-message"},issue.text),
        el("span",{class:"issue-affected",title:full ? "" : issue.products.join(", ")},affected));
    })) : el("p",{},"当前无缺项。"),
    el("a",{href:data.reference,target:"_blank",rel:"noopener"},"平台官方说明"));
}
async function renderOutput() {
  const key=JSON.stringify([state.run.id,state.platform,state.language,state.run.items.map(i=>[i.revision,i.status])]);
  if (state.outputKey===key || state.editing) return;
  state.outputKey=key;
  try {
    const search=new URLSearchParams({platform:state.platform,language:state.language});
    const data=await (await api(base()+"/results?"+search)).json();
    if (state.outputKey!==key || !resultView() || state.editing) return;
    const showTemplate=data.format==="template" || (data.platform==="shopify" && data.language!==languages()[0]);
    const template=showTemplate ? $("#seller-options") || el("details",{id:"seller-options",class:"details"},
      el("summary",{},"使用店铺模板"),
      el("p",{class:"muted"},"选择卖家后台模板，下载平台包时自动填表。"),
      el("input",{id:"seller-template",type:"file",accept:".csv,.xlsx","aria-label":"店铺模板"}),
      el("textarea",{id:"mapping","aria-label":"字段映射",placeholder:"字段映射（适用时提供）"})) : null;
    replace($("#output"),el("div",{class:"detail-head"},el("div",{},el("h2",{},"批次结果"),
      el("p",{class:"muted"},`${data.approved_count} / ${data.saved_count} 款已确认 · ${data.format_label}`))),
      data.rows.length ? el("div",{class:"table-wrap"},resultTable(data)) : el("p",{class:"muted"},"当前选择暂无草稿。"),
      data.rows.length>100 ? el("p",{class:"muted"},"表格最多预览 100 行。") : null,
      issuePanel(data),
      template);
  } catch (error) {
    state.outputKey="";
    notify(error.message);
  }
}
function render() {
  if (!state.run) return;
  const run=state.run;
  const results=resultView();
  $("#welcome").hidden=true;
  $("#work").hidden=false;
  $("#workspace").hidden=results;
  $("#output").hidden=!results;
  $("#progress").setAttribute("aria-current",String(!results));
  $("#results").setAttribute("aria-current",String(results));
  $("#title").textContent=run.settings.demo ? "ABO 商品演示" : run.name;
  const ready=run.items.filter(i=>i.drafts && Object.keys(i.drafts).length).length;
  const approved=run.items.filter(confirmed).length;
  $("#export").textContent=results ? "下载平台包" : "导出已确认";
  $("#export").disabled=results ? !run.items.some(item=>confirmed(item) && draftFor(item)) : !approved;
  $("#counts").textContent=`${ready} / ${run.items.length} 款已生成 · ${approved} 款已确认`+(run.source_count>run.items.length ? ` · 源表 ${run.source_count} 款` : "");
  select($("#platform"),run.settings.platforms.map(p=>[p,run.platform_labels[p]||p]),state.platform);
  select($("#language"),languages().map(l=>[l,languageLabels[l]||l]),state.language);
  if (results) renderOutput();
  else { renderSidebar(); renderDetail(); }
}
async function poll() {
  if (state.busy) return;
  state.busy=true;
  try {
    const data=await (await api("/api/runs")).json();
    const fixed=view().get("run");
    const id=fixed || data.runs[0]?.id;
    select($("#runs"),data.runs.map(r=>[r.id,r.name]),id);
    if (!id) return;
    const response=await (await api("/api/runs/"+id)).json();
    if (state.run?.id!==id) {
      state.item=response.items[0]?.key;
      state.platform=response.settings.platforms[0];
      state.language=response.settings.language;
      state.editing=null;
      $("#output").replaceChildren();
    }
    const requested=view().get("run");
    if (requested && requested!==id) return;
    state.run=response;
    render();
  } catch (error) { notify(error.message); }
  finally { state.busy=false; }
}
$("#runs").onchange=event => navigate(event.target.value,resultView());
$("#progress").onclick=()=>navigate(state.run?.id);
$("#results").onclick=()=>navigate(state.run?.id,true);
$("#export").onclick=()=>perform(()=>download(resultView() ? "current" : "all"));
$("#close").onclick=()=>$("#editor").close();
for (const field of ["language","platform"]) {
  $("#"+field).onchange=event => {
    if (state.editing) {
      event.target.value=state[field];
      notify("请先保存或取消正在编辑的字段。");
      return;
    }
    state[field]=event.target.value;
    $("#output").replaceChildren();
    render();
  };
}
window.addEventListener("hashchange",() => {
  const fixed=view().get("run");
  if (state.run && (!fixed || fixed===state.run.id)) render();
  else $("#work").hidden=true;
  poll();
});
await poll();
setInterval(poll,1600);
