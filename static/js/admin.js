(() => {
  const context = () => window.VIDRANA_CONTEXT || {};
  const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const fmt = value => Number(value || 0).toLocaleString('fa-IR');
  function channelActions(user) {
    const mark = (user.is_verified ? '<span class="verified-badge">✓</span>' : '') + (user.is_business ? '<span class="business-badge">🏭</span>' : '');
    return `<article class="admin-channel-result">
      <div class="admin-channel-identity">
        <div class="admin-avatar">${user.avatar_url ? `<img src="${escapeHtml(user.avatar_url)}" alt="">` : escapeHtml((user.display_name || 'و').slice(0,1))}</div>
        <div class="admin-channel-copy"><strong>${escapeHtml(user.display_name)} ${mark} ${user.is_admin ? '<span class="admin-role">مدیر</span>' : ''}</strong>
          <span>@${escapeHtml(user.handle)} · شناسه ${fmt(user.id)}</span>
          <small>${fmt(user.followers)} دنبال‌کننده · ${fmt(user.video_count)} ویدیو · ${user.is_banned ? 'مسدود' : 'فعال'}</small>
        </div>
      </div>
      <div class="admin-channel-actions">
        <button class="btn ${user.is_verified ? 'btn-outline' : 'btn-primary'}" onclick="adminVerify(${user.id},${!user.is_verified})">${user.is_verified ? 'برداشتن تیک آبی' : 'اعطای تیک آبی ✓'}</button>
        <button class="btn ${user.is_business ? 'btn-outline' : 'btn-business'}" onclick="adminBusiness(${user.id},${!user.is_business})">${user.is_business ? 'برداشتن نشان کسب‌وکار' : 'اعطای نشان کسب‌وکار 🏭'}</button>
        ${user.is_admin ? '<span class="admin-role">حساب مدیر</span>' : `<button class="btn ${user.is_banned ? 'btn-success' : 'btn-danger'}" onclick="adminBan(${user.id},${!user.is_banned})">${user.is_banned ? 'رفع مسدودی' : 'مسدودکردن'}</button>`}
      </div>
    </article>`;
  }
  async function render() {
    const c = context();
    if (!c.getMe || !c.getMe()) { c.requireLogin?.(); return; }
    if (!c.getMe().is_admin) { c.$('appMain').innerHTML = '<div class="empty">دسترسی مدیریت نداری.</div>'; return; }
    c.$('appMain').innerHTML = `<div class="admin-page">
      <div class="admin-title-row"><div><span class="eyebrow">مدیریت و نظارت</span><h1 class="page-title">پنل مدیریت ویدانا</h1><p class="muted">همه کارهای مدیریتی را از همین صفحه انجام بده.</p></div><button class="btn btn-outline" onclick="renderAdmin()">↻ تازه‌سازی</button></div>
      <div id="adminStats" class="admin-stats"><div class="admin-stat-skeleton"></div><div class="admin-stat-skeleton"></div><div class="admin-stat-skeleton"></div></div>
      <section class="admin-panel-card"><div class="admin-panel-heading"><div><span class="admin-step">۱</span><div><h2>پیدا کردن کانال</h2><p>آیدی، نام نمایشی یا شناسه عددی کانال را وارد کن.</p></div></div></div>
        <form class="admin-search-form" onsubmit="adminSearchChannels(event)"><input id="adminChannelQuery" type="search" autocomplete="off" placeholder="مثلاً minecraft_gamer یا نام کانال"><button class="btn btn-primary">جست‌وجو</button></form>
        <div id="adminChannelResults" class="admin-channel-results"><div class="admin-empty">برای شروع نام یا آیدی یک کانال را جست‌وجو کن.</div></div>
      </section>
      <section class="admin-panel-card"><div class="admin-panel-heading"><div><span class="admin-step">۲</span><div><h2>آخرین ویدیوها</h2><p>ویدیوهای تازه منتشرشده را مدیریت کن.</p></div></div></div><div id="adminVideos" class="admin-video-list"><div class="admin-empty">در حال دریافت اطلاعات...</div></div></section>
    </div>`;
    try {
      const d = await c.api('/api/admin/overview');
      c.$('adminStats').innerHTML = [['کاربران',d.totals.users,'◉'],['ویدیوها',d.totals.videos,'▶'],['مسدودشده‌ها',d.totals.banned,'⊘']].map(([label,value,icon])=>`<div class="admin-stat"><span class="admin-stat-icon">${icon}</span><div><strong>${fmt(value)}</strong><small>${label}</small></div></div>`).join('');
      c.$('adminVideos').innerHTML = d.videos.length ? d.videos.map(v=>`<article class="admin-video-row"><div class="admin-video-icon">▶</div><div class="admin-video-meta"><b>${escapeHtml(v.title)}</b><span>${escapeHtml(v.display_name)} · @${escapeHtml(v.handle)}</span><small>${escapeHtml(v.category)}</small></div><button class="btn btn-danger btn-small" onclick="adminDeleteVideo(${v.id})">حذف</button></article>`).join('') : '<div class="admin-empty">هنوز ویدیویی منتشر نشده.</div>';
    } catch (error) { c.toast?.(error.message,true); }
  }
  async function search(event) {
    event?.preventDefault();
    const c=context(); const input=c.$('adminChannelQuery'); const host=c.$('adminChannelResults');
    const q=input?.value.trim() || '';
    if(q.length<2&&!/^\d+$/.test(q)){host.innerHTML='<div class="admin-empty">حداقل دو حرف وارد کن.</div>';return;}
    host.innerHTML='<div class="admin-empty">در حال جست‌وجوی کانال‌ها...</div>';
    try {
      const d=await c.api('/api/admin/channels?q='+encodeURIComponent(q));
      host.innerHTML=d.channels.length?d.channels.map(channelActions).join(''):'<div class="admin-empty">هیچ کانالی با این مشخصات پیدا نشد.</div>';
    } catch(error){host.innerHTML=`<div class="admin-empty admin-error">${escapeHtml(error.message)}</div>`;}
  }
  async function action(path, body, successMessage) {
    const c=context();
    try { await c.api(path,{method:'POST',body:JSON.stringify(body)}); c.toast(successMessage); await search(); }
    catch(error){c.toast(error.message,true);}
  }
  async function delVideo(id) {
    const c=context();
    if(!confirm('این ویدیو برای همیشه حذف شود؟')) return;
    try {await c.api('/api/admin/video/'+id+'/delete',{method:'POST',body:'{}'});c.toast('ویدیو حذف شد.');await render();}
    catch(error){c.toast(error.message,true);}
  }
  window.VIDRANA_ADMIN = {render};
  window.renderAdmin = render;
  window.adminSearchChannels = search;
  window.adminDeleteVideo = delVideo;
  window.adminVerify = (id,verified)=>action('/api/admin/user/'+id+'/verify',{verified},verified?'تیک آبی اعطا شد.':'تیک آبی برداشته شد.');
  window.adminBusiness = (id,is_business)=>action('/api/admin/user/'+id+'/business',{is_business},is_business?'نشان کسب‌وکار اعطا شد.':'نشان کسب‌وکار برداشته شد.');
  window.adminBan = (id,banned)=>{if(confirm(banned?'این کانال مسدود شود؟':'مسدودی کانال برداشته شود؟'))action('/api/admin/user/'+id+'/ban',{banned},banned?'کانال مسدود شد.':'مسدودی برداشته شد.');};
})();
