(() => {
  const tg = window.Telegram?.WebApp;
  tg?.ready(); tg?.expand();
  const initData = tg?.initData || "";
  const $ = (id) => document.getElementById(id);
  const notice = (text, error=false) => { const n=$("notice"); n.textContent=text; n.classList.toggle("error",error); n.classList.remove("hidden"); setTimeout(()=>n.classList.add("hidden"),4500); };
  async function api(path, method="GET", data) {
    const res=await fetch(path,{method,headers:{"Content-Type":"application/json","X-Telegram-Init-Data":initData},body:data===undefined?undefined:JSON.stringify(data)});
    const body=await res.json().catch(()=>({detail:"پاسخ سرور قابل خواندن نیست."}));
    if(!res.ok) throw new Error(body.detail||"درخواست ناموفق بود."); return body;
  }
  const makeButton=(text,action,cls="small-btn")=>{const b=document.createElement("button");b.type="button";b.className=cls;b.textContent=text;b.addEventListener("click",action);return b;};
  async function load(){
    try{
      if(!initData) throw new Error("این پنل را از دکمه «مینی‌اپ مدیریت» داخل ربات باز کنید.");
      const state=await api("/api/state");
      $("channel").value=state.channel_id||""; $("timezone").textContent=`منطقه زمانی: ${state.timezone}`;
      const select=$("template-select"); select.replaceChildren();
      if(!state.templates.length){const o=document.createElement("option");o.value="";o.textContent="ابتدا یک الگو اضافه کنید";select.append(o);}
      state.templates.forEach(t=>{const o=document.createElement("option");o.value=t.id;o.textContent=`#${t.id} · ${t.body.slice(0,65).replace(/\s+/g," ")}`;select.append(o);});
      const templates=$("templates");templates.replaceChildren();
      if(!state.templates.length) templates.append(empty("هنوز الگویی ثبت نشده است."));
      state.templates.forEach(t=>{const item=document.createElement("article");item.className="item";const text=document.createElement("div");text.className="item-text";text.textContent=t.body;const actions=document.createElement("div");actions.className="item-actions";actions.append(makeButton("حذف الگو",async()=>{if(!confirm("این الگو و زمان‌بندی‌های مربوط به آن حذف شوند؟"))return;try{await api(`/api/templates/${t.id}`,"DELETE");notice("الگو حذف شد.");await load();}catch(e){notice(e.message,true);}},"small-btn danger"));item.append(text,actions);templates.append(item);});
      const schedules=$("schedules");schedules.replaceChildren();
      if(!state.schedules.length)schedules.append(empty("هنوز زمان‌بندی‌ای ندارید."));
      state.schedules.forEach(s=>{const item=document.createElement("article");item.className="item";const main=document.createElement("div");main.className="item-main";const info=document.createElement("div");info.className="item-text";info.textContent=`${s.enabled?"🟢 فعال":"⏸ متوقف"} · ${s.hhmm}\n${s.body}`;main.append(info);const actions=document.createElement("div");actions.className="item-actions";actions.append(makeButton(s.enabled?"توقف":"فعال‌سازی",async()=>{try{await api(`/api/schedules/${s.id}`,"PATCH",{enabled:!s.enabled});await load();}catch(e){notice(e.message,true);}}));actions.append(makeButton("حذف",async()=>{if(!confirm("این زمان‌بندی حذف شود؟"))return;try{await api(`/api/schedules/${s.id}`,"DELETE");await load();notice("زمان‌بندی حذف شد.");}catch(e){notice(e.message,true);}},"small-btn danger"));item.append(main,actions);schedules.append(item);});
    }catch(e){notice(e.message,true);}
  }
  function empty(text){const e=document.createElement("div");e.className="empty";e.textContent=text;return e;}
  $("refresh").addEventListener("click",load);
  $("save-channel").addEventListener("click",async()=>{try{await api("/api/channel","PUT",{channel_id:$("channel").value});notice("کانال ذخیره شد.");}catch(e){notice(e.message,true);}});
  $("add-template").addEventListener("click",async()=>{try{await api("/api/templates","POST",{body:$("new-template").value});$("new-template").value="";notice("الگو افزوده شد.");await load();}catch(e){notice(e.message,true);}});
  $("add-schedule").addEventListener("click",async()=>{try{const template_id=Number($("template-select").value);if(!template_id)throw new Error("ابتدا یک الگو انتخاب کنید.");await api("/api/schedules","POST",{template_id,hhmm:$("send-time").value});notice("زمان‌بندی روزانه ثبت شد.");await load();}catch(e){notice(e.message,true);}});
  load();
})();
