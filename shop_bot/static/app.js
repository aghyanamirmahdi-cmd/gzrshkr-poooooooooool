(() => {
  'use strict';
  const tg = window.Telegram?.WebApp;
  const match = location.pathname.match(/\/shop\/(\d+)\//);
  const shopId = match ? Number(match[1]) : 0;
  const api = `/shop/${shopId}/api`;
  const media = id => id ? `/shop/${shopId}/media/${id}` : '';
  const asset = name => `/shop/${shopId}/asset/${name}`;
  const state = {meta:null,screen:'home',previous:'home',category:null,query:'',sort:'new',inStock:false,activeOrders:false,onSale:false,minPrice:'',maxPrice:'',products:[],cart:null,product:null,selectedVariant:null,slide:0,favorites:new Set(),shipping:[],coupon:'',couponDiscount:0,checkoutKey:null,page:1,pages:1,giftOptions:null,giftStep:0,giftAnswers:{recipient:'any',age:'18_30',occasion:'none',interests:[],budget_max:null},giftResults:[],giftHasMore:false,giftOffset:0,giftRelaxed:[],giftBusy:false};
  const view = document.getElementById('view');
  const toastNode = document.getElementById('toast');
  const backButton = document.getElementById('backButton');
  const ordersButton = document.getElementById('ordersButton');
  const nav = document.querySelector('.bottom-nav');
  const fa = n => String(n ?? 0).replace(/[0-9]/g, d => '۰۱۲۳۴۵۶۷۸۹'[Number(d)]);
  const money = n => new Intl.NumberFormat('fa-IR').format(Number(n || 0));
  const el = (tag, cls, text) => { const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node; };
  const button = (text, cls, handler) => { const b=el('button',cls,text); b.type='button'; b.addEventListener('click',handler); return b; };
  const toast = text => { toastNode.textContent=text; toastNode.classList.add('show'); setTimeout(()=>toastNode.classList.remove('show'),2100); };
  const haptic = type => { try { tg?.HapticFeedback?.impactOccurred(type || 'light'); } catch (_) {} };
  const request = async (path, options={}) => {
    const initData = tg?.initData || '';
    if (!initData) throw new Error('این فروشگاه باید از داخل تلگرام باز شود.');
    const response = await fetch(api + path, { ...options, headers: { 'Authorization': `tma ${initData}`, ...(options.body ? {'Content-Type':'application/json'} : {}), ...(options.headers || {}) } });
    const data = await response.json().catch(()=>({}));
    if (!response.ok) throw new Error(data?.error?.message || 'ارتباط با فروشگاه برقرار نشد.');
    return data;
  };
  const json = (method, body) => ({method,body:JSON.stringify(body)});
  function showError(err){ toast(err?.message || 'خطایی رخ داد.'); }
  function setScreen(name){ state.previous=state.screen; state.screen=name; render(); haptic(); }
  function navActive(name){ nav.querySelectorAll('.nav-item').forEach(x=>x.classList.toggle('active',x.dataset.nav===name)); }
  function updateHeader(){
    document.getElementById('shopTitle').textContent=state.meta?.settings?.shop_name || 'فروشگاه';
    document.getElementById('shopSubtitle').textContent=state.meta?.settings?.welcome_text || 'انتخاب‌های دوست‌داشتنی';
    const logo=document.getElementById('brandMark');
    if(state.meta?.settings?.logo_url){const im=el('img');im.src=state.meta.settings.logo_url;im.alt='لوگو';logo.replaceChildren(im);}else{logo.textContent=(state.meta?.settings?.shop_name||'ش').trim().slice(0,1);}
  }
  function updateCartCount(){ request('/cart').then(c=>{state.cart=c;document.getElementById('cartCount').textContent=fa(c.count);}).catch(()=>{}); }
  function imgNode(src, alt, cls){const wrap=el('div',cls||'image-placeholder');if(src){const im=el('img');im.src=src;im.alt=alt||'';im.loading='lazy';im.onerror=()=>{wrap.replaceChildren(el('span','', '✧'));};wrap.replaceChildren(im);}else wrap.textContent='✧';return wrap;}
  function section(title, actionText, handler){const h=el('div','section-head');h.append(el('h2','',title));if(actionText)h.append(button(actionText,'text-button',handler));return h;}
  function renderHome(){
    view.replaceChildren(); view.className='view fade-in';
    const hero=el('section','hero');
    if(state.meta.settings.banner_url){const im=el('img','banner-image');im.src=state.meta.settings.banner_url;im.alt='';hero.append(im,el('div','banner-shade'));}
    hero.append(el('span','eyebrow','مجموعه‌ای با سلیقه انتخاب شده'));
    hero.append(el('h1','',state.meta.settings.shop_name || 'خوش آمدی'));
    hero.append(el('p','',state.meta.settings.welcome_text || 'محصولات تازه را کشف کن.'));
    hero.append(button('دیدن محصولات  ←','hero-action',()=>loadProducts(null)));
    view.append(hero);
    const giftEntry=el('section','gift-home-card');
    const giftCopy=el('div','');giftCopy.append(el('span','gift-kicker','راهنمای انتخاب هدیه'),el('h2','','برای انتخاب یک هدیه‌ی خوب کمک می‌خواهی؟'),el('p','','با چند انتخاب ساده، پیشنهادهای موجود و متناسب با بودجه‌ات را پیدا کن.'));
    giftEntry.append(giftCopy,button('🎁 شروع کادویاب','primary-button',startGift));view.append(giftEntry);
    const categories=state.meta.categories||[];
    view.append(section('دسته‌بندی‌ها','همه دسته‌ها',()=>{state.category=null;loadProducts(null);}));
    const chips=el('div','category-row');
    chips.append(button('همه','chip active',()=>loadProducts(null)));
    categories.forEach(c=>chips.append(button(c.title,'chip',()=>loadProducts(c.id))));
    view.append(chips);
    const featured=state.meta.featured||[];
    view.append(section('انتخاب‌های امروز','مشاهده همه',()=>loadProducts(null)));
    view.append(productGrid(featured));
    const about=el('p','muted mt-12',state.meta.settings.about_text||''); about.style.fontSize='10px';about.style.lineHeight='2';view.append(about);
  }
  const priceLabel=p=>`${p.price_varies?'از ':''}${money(p.display_price)} تومان`;
  function productGrid(products){
    const grid=el('div','product-grid');
    if(!products.length){grid.append(el('div','empty-state','محصولی در این بخش پیدا نشد.'));return grid;}
    products.forEach(p=>{
      const card=el('article','product-card');card.addEventListener('click',()=>openProduct(p.id));
      const photo=imgNode(media(p.image_id),p.title,'product-image');
      if(p.compare_price>p.price&&p.display_price===p.price){const tag=el('span','sale-tag',`٪${fa(Math.round((p.compare_price-p.price)*100/p.compare_price))}`);photo.append(tag);}
      const fav=button(state.favorites.has(p.id)?'♥':'♡','favorite-button',async e=>{e.stopPropagation();try{const d=await request(`/favorites/${p.id}`,{method:'POST'});if(d.favorite)state.favorites.add(p.id);else state.favorites.delete(p.id);fav.textContent=d.favorite?'♥':'♡';haptic('soft');}catch(err){showError(err);}});photo.append(fav);
      card.append(photo);
      const info=el('div','product-info');info.append(el('h3','',p.title));
      const meta=el('div','product-meta');const price=el('span','price',priceLabel(p));if(p.compare_price>p.price&&p.display_price===p.price)price.append(el('small','old-price',money(p.compare_price)));meta.append(price,el('small','stock-note',p.stock>0?'موجود':'ناموجود'));info.append(meta);card.append(info);grid.append(card);
    });
    return grid;
  }
  async function loadProducts(category,page=1){
    try{
      state.category=category;state.page=page;
      view.replaceChildren();view.className='view fade-in';view.append(section('محصولات فروشگاه','بازگشت به خانه',()=>setScreen('home')));
      const skeletons=el('div','product-grid');for(let i=0;i<6;i++){const card=el('div','product-card');const photo=el('div','skeleton');photo.style.height='152px';const info=el('div','product-info');const title=el('div','skeleton');title.style.height='13px';title.style.marginBottom='12px';const price=el('div','skeleton');price.style.height='11px';price.style.width='65%';info.append(title,price);card.append(photo,info);skeletons.append(card);}view.append(skeletons);
      const qs=new URLSearchParams({page:String(page),limit:'12',sort:state.sort});if(category)qs.set('category',category);if(state.query)qs.set('q',state.query);if(state.inStock)qs.set('in_stock','1');if(state.onSale)qs.set('on_sale','1');if(state.minPrice)qs.set('min_price',state.minPrice);if(state.maxPrice)qs.set('max_price',state.maxPrice);
      const d=await request(`/products?${qs}`);state.products=d.items;state.page=d.page;state.pages=d.pages;state.total=d.total;setScreen('catalog');
    }catch(e){showError(e);}
  }
  function renderCatalog(){
    view.replaceChildren();view.className='view fade-in';view.append(section('محصولات فروشگاه','بازگشت به خانه',()=>setScreen('home')));
    const search=el('div','search-wrap');const input=el('input');input.placeholder='نام محصول را جستجو کن…';input.value=state.query;input.addEventListener('keydown',e=>{if(e.key==='Enter'){state.query=input.value;loadProducts(state.category);}});const go=button('جستجو','primary-button',()=>{state.query=input.value;loadProducts(state.category);});go.style.width='86px';search.append(input,go);
    const sort=el('select','filter-select');[['new','جدیدترین'],['best','پرفروش‌ترین'],['discount','بیشترین تخفیف'],['popular','محبوب‌ترین'],['price_asc','ارزان‌ترین'],['price_desc','گران‌ترین']].forEach(([v,t])=>{const o=el('option','',t);o.value=v;sort.append(o);});sort.value=state.sort;sort.addEventListener('change',()=>{state.sort=sort.value;loadProducts(state.category,1);});search.append(sort);view.append(search);
    const chips=el('div','category-row');chips.append(button('همه','chip'+(!state.category?' active':''),()=>loadProducts(null,1)));state.meta.categories.forEach(c=>chips.append(button(c.title,'chip'+(state.category===c.id?' active':''),()=>loadProducts(c.id,1))));chips.prepend(button(state.inStock?'✓ فقط موجود':'فقط موجود','chip'+(state.inStock?' active':''),()=>{state.inStock=!state.inStock;loadProducts(state.category,1);}));chips.prepend(button(state.onSale?'✓ تخفیف‌دار':'تخفیف‌دار','chip'+(state.onSale?' active':''),()=>{state.onSale=!state.onSale;loadProducts(state.category,1);}));view.append(chips);
    const range=el('div','search-wrap');const digits=v=>v.replace(/[۰-۹]/g,c=>'۰۱۲۳۴۵۶۷۸۹'.indexOf(c)).replace(/[٠-٩]/g,c=>'٠١٢٣٤٥٦٧٨٩'.indexOf(c)).replace(/\D/g,'').slice(0,9);
    const [low,high]=[['از قیمت',state.minPrice],['تا قیمت',state.maxPrice]].map(([t,v])=>{const i=el('input');i.placeholder=t;i.inputMode='numeric';i.value=v;i.style.minWidth='0';return i;});
    range.append(low,high,button('اعمال','secondary-button',()=>{state.minPrice=digits(low.value);state.maxPrice=digits(high.value);loadProducts(state.category,1);}));range.lastChild.style.width='86px';const panel=el('details');panel.open=Boolean(state.inStock||state.onSale||state.minPrice||state.maxPrice);panel.style.margin='10px 0';const toggles=el('div','category-row');toggles.append(...[...chips.children].slice(0,2));panel.append(el('summary','','⚙ فیلترها'),toggles,range);view.append(panel);
    if(state.query||state.category||state.inStock||state.onSale||state.minPrice||state.maxPrice||state.sort!=='new')view.append(button('✕ حذف فیلترها','text-button',()=>{Object.assign(state,{query:'',sort:'new',inStock:false,onSale:false,minPrice:'',maxPrice:''});loadProducts(null,1);}));
    const recent=readRecent();if(recent.length){const row=el('div','category-row');recent.forEach(r=>row.append(button(r.title,'chip',()=>openProduct(r.id))));view.append(el('p','','اخیراً دیده‌شده'),row,button('پاک کردن دیده‌شده‌ها','text-button',()=>{try{localStorage.removeItem(recentKey);}catch(_){}renderCatalog();}));}
    view.append(el('p','',`${fa(state.total||0)} محصول پیدا شد`),productGrid(state.products));
    if(state.pages>1){const pager=el('div','pagination');const prev=button('قبلی','secondary-button',()=>loadProducts(state.category,state.page-1));prev.disabled=state.page<=1;const next=button('بعدی','secondary-button',()=>loadProducts(state.category,state.page+1));next.disabled=state.page>=state.pages;pager.append(prev,el('span','',`صفحه ${fa(state.page)} از ${fa(state.pages)}`),next);view.append(pager);}
  }
  const recentKey=`recent:${location.pathname}`;
  function readRecent(){try{const v=JSON.parse(localStorage.getItem(recentKey)||'[]');return Array.isArray(v)?v:[];}catch(_){return [];}}
  function saveRecent(p){try{localStorage.setItem(recentKey,JSON.stringify([{id:p.id,title:p.title},...readRecent().filter(x=>x.id!==p.id)].slice(0,5)));}catch(_){}}
  async function openProduct(id){
    try{state.product=await request(`/products/${id}`);saveRecent(state.product);state.selectedVariant=null;state.slide=0;state.qty=1;if(state.screen!=='product')state.productFrom=state.screen;setScreen('product');}
    catch(e){showError(e);}
  }
  const topButton=button('↑','icon-button',()=>window.scrollTo({top:0,behavior:'smooth'}));topButton.setAttribute('aria-label','برگشت به بالا');
  Object.assign(topButton.style,{position:'fixed',left:'14px',bottom:'90px',zIndex:'20',display:'none'});document.body.append(topButton);
  window.addEventListener('scroll',()=>{topButton.style.display=window.scrollY>400?'':'none';},{passive:true});
  function renderProduct(){
    const p=state.product;view.replaceChildren();view.className='view fade-in';
    const card=el('section','product-detail');const gallery=el('div','gallery');const images=p.images||[];const image=el('img');image.alt=p.title;if(images.length)image.src=media(images[state.slide]?.id);else image.style.display='none';gallery.append(image);
    if(images.length>1){const dots=el('div','gallery-dots');images.forEach((_,i)=>{const dot=el('i',i===state.slide?'active':'');dots.append(dot);});gallery.append(dots);gallery.addEventListener('touchstart',e=>{state.touchX=e.touches[0].clientX;},{passive:true});gallery.addEventListener('touchend',e=>{const delta=e.changedTouches[0].clientX-state.touchX;if(Math.abs(delta)>35){state.slide=(state.slide+(delta<0?1:images.length-1))%images.length;renderProduct();}},{passive:true});}
    const content=el('div','detail-content');content.append(el('h1','',p.title));const priceNode=el('span','detail-price',priceLabel(p));content.append(priceNode);if(p.compare_price>p.price&&p.display_price===p.price)content.append(el('small','old-price',money(p.compare_price)+' تومان'));
    if(p.compare_price>p.price&&p.display_price===p.price)content.append(el('p','',`${fa(Math.round((p.compare_price-p.price)*100/p.compare_price))}٪ تخفیف`));
    content.append(el('p','',p.description||'توضیحی برای این محصول ثبت نشده است.'));
    let chosen=null;
    if((p.variants||[]).length){content.append(el('strong','','انتخاب رنگ / سایز'));const variants=el('div','variant-list');p.variants.forEach(v=>{const label=[v.color||'',v.size?`سایز ${v.size}`:''].filter(Boolean).join(' · ')||v.title;const b=button(`${label} · ${v.stock>0?'موجود':'ناموجود'}`,'variant'+(state.selectedVariant===v.id?' selected':''),()=>{state.selectedVariant=v.id;renderProduct();});b.disabled=v.stock<=0;variants.append(b);});content.append(variants);chosen=p.variants.find(v=>v.id===state.selectedVariant)||null;}
    const stock=p.variants?.length?(chosen?.stock||0):p.stock;
    if(chosen)priceNode.textContent=`${money(p.price+(chosen.price_delta||0))} تومان`;
    const add=button('افزودن به سبد خرید','primary-button',async()=>{try{await request('/cart',json('POST',{product_id:p.id,quantity:state.qty,variant_id:chosen?.id||null}));updateCartCount();state.couponDiscount=0;toast('به سبد خرید اضافه شد');haptic('medium');setScreen('cart');}catch(e){showError(e);}});add.disabled=stock<=0 || (p.variants?.length&&!chosen) || (chosen && p.price+(chosen.price_delta||0)<0);if(stock>0&&stock<=3&&(!p.variants?.length||chosen))content.append(el('p','',`⚠ فقط ${fa(stock)} عدد مانده`));state.qty=Math.max(1,Math.min(state.qty||1,stock,99));const qtyBox=el('div','qty-control');const qtyText=el('span','',fa(state.qty));const step=n=>{state.qty=Math.max(1,Math.min(state.qty+n,stock,99));qtyText.textContent=fa(state.qty);};qtyBox.append(button('−','',()=>step(-1)),qtyText,button('+','',()=>step(1)));if(stock>0)content.append(qtyBox);content.append(add);
    const fav=button(state.favorites.has(p.id)?'♥ حذف از علاقه‌مندی‌ها':'♡ افزودن به علاقه‌مندی‌ها','secondary-button',async()=>{try{const d=await request(`/favorites/${p.id}`,{method:'POST'});if(d.favorite)state.favorites.add(p.id);else state.favorites.delete(p.id);fav.textContent=d.favorite?'♥ حذف از علاقه‌مندی‌ها':'♡ افزودن به علاقه‌مندی‌ها';haptic('soft');}catch(e){showError(e);}});fav.style.marginTop='9px';content.append(fav);
    const share=button('↗ اشتراک‌گذاری','secondary-button',async()=>{const bot=state.meta.bot?.username;const url=bot?`https://t.me/${bot}?start=p_${p.id}`:location.href.split('#')[0];const text=`${p.title} — ${priceLabel(p)}`;const link=`https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`;if(tg?.openTelegramLink)tg.openTelegramLink(link);else window.open(link,'_blank');});share.style.marginTop='9px';content.append(share);
    card.append(gallery,content);view.append(card);
    if(p.stock<=0){const bell=button('🔔 خبرم کن وقتی موجود شد','secondary-button',async()=>{try{await request(`/products/${p.id}/alert`,{method:'POST'});bell.disabled=true;bell.textContent='✓ وقتی موجود شد خبرت می‌کنیم';}catch(e){showError(e);}});bell.style.marginTop='9px';content.append(bell);}
    const box=el('div');content.append(box);
    const showReviews=d=>{box.replaceChildren(el('h3','',d.count?`نظرها: ★ ${fa(d.average)} از ۵ (${fa(d.count)} نظر)`:'هنوز نظری ثبت نشده'));d.items.forEach(r=>box.append(el('p','',`${'★'.repeat(r.rating)} ${r.name||'کاربر'}${r.comment?`: ${r.comment}`:''}`)));if(!d.can_review)return;const stars=el('select','filter-select');[5,4,3,2,1].forEach(n=>{const o=el('option','','★'.repeat(n));o.value=n;stars.append(o);});const note=el('input');note.placeholder='نظرت درباره محصول (اختیاری)';note.maxLength=500;box.append(stars,note,button('ثبت نظر','secondary-button',async()=>{try{showReviews(await request(`/products/${p.id}/reviews`,json('POST',{rating:Number(stars.value),comment:note.value})));toast('نظرت ثبت شد');}catch(e){showError(e);}}));};
    request(`/products/${p.id}/reviews`).then(showReviews).catch(()=>{});
    if(p.category_id)request(`/products?category=${p.category_id}&limit=7&in_stock=1`).then(d=>{const items=d.items.filter(x=>x.id!==p.id).slice(0,6);if(items.length&&card.isConnected)view.append(section('محصولات مشابه'),productGrid(items));}).catch(()=>{});
  }
  async function renderCart(){
    const cart=await request('/cart');state.cart=cart;
    state.couponDiscount=0;
    if(state.coupon&&cart.items.length){try{state.couponDiscount=(await request('/coupon',json('POST',{code:state.coupon}))).discount;}catch(e){state.coupon='';showError(e);}}let offer={discount:0};if(cart.items.length){try{offer=await request('/offers');}catch(e){showError(e);}}const useOffer=offer.discount>state.couponDiscount;if(useOffer)state.couponDiscount=offer.discount;document.getElementById('cartCount').textContent=fa(cart.count);view.replaceChildren();view.className='view fade-in';view.append(section('سبد خرید','ادامه خرید',()=>loadProducts(null)));
    if(!cart.items.length){view.append(empty('سبد خریدت هنوز خالی است','یک محصول جذاب برای خودت پیدا کن.','رفتن به محصولات',()=>loadProducts(null)));return;}
    const list=el('div','cart-list');cart.items.forEach(item=>{const row=el('div','cart-row');row.append(imgNode(mediaFromUrl(item.image_url),item.title));const middle=el('div');middle.append(el('h3','',item.title));if(item.variant_title)middle.append(el('p','',item.variant_title));middle.append(el('strong','',`${money(item.unit_price)} تومان`));if(item.problem)middle.append(el('p','',`⚠ ${item.problem}`));const qty=el('div','qty-control');qty.append(button('−','',()=>changeQty(item.id,item.quantity-1)),el('span','',fa(item.quantity)),button('+','',()=>changeQty(item.id,item.quantity+1)));middle.append(qty);row.append(middle,el('strong','',money(item.line_total)));list.append(row);});view.append(list);
    const summary=el('div','cart-summary');summary.append(summaryLine('جمع کالاها',`${money(cart.subtotal)} تومان`));const coupon=el('div','search-wrap');const code=el('input');code.placeholder='کد تخفیف داری؟';code.value=state.coupon;coupon.append(code,button('اعمال','secondary-button',async()=>{try{const d=await request('/coupon',json('POST',{code:code.value}));state.coupon=code.value;state.couponDiscount=d.discount;toast(`تخفیف ${money(d.discount)} تومان اعمال شد`);renderCart();}catch(e){showError(e);}}));summary.append(coupon);if(offer.can_spin){const spin=button('🎡 گردونه‌ی شانس را بچرخان','secondary-button',async()=>{spin.disabled=true;try{const r=await request('/wheel',{method:'POST'});toast(`${fa(r.percent)}٪ تخفیف بردی!`);await renderCart();}catch(e){showError(e);spin.disabled=false;}});summary.append(spin);}if(state.couponDiscount)summary.append(summaryLine(useOffer?offer.label:'تخفیف',`− ${money(state.couponDiscount)} تومان`));const freeMin=state.meta?.settings?.free_shipping_min||0,payable=cart.subtotal-state.couponDiscount;summary.append(summaryLine('هزینه ارسال',freeMin&&payable>=freeMin?'رایگان':'در مرحله بعد'));if(freeMin&&payable<freeMin)summary.append(el('p','muted',`${money(freeMin-payable)} تومان تا ارسال رایگان`));summary.append(summaryLine('جمع نهایی قبل از ارسال',`${money(cart.subtotal-state.couponDiscount)} تومان`,'total'));const checkoutBtn=button('ادامه و ثبت نشانی  ←','primary-button',()=>renderCheckout(cart));checkoutBtn.disabled=cart.items.some(i=>i.problem);checkoutBtn.dataset.action='checkout';summary.append(checkoutBtn);let armed=false;const clear=button('خالی کردن سبد','text-button',async()=>{if(!armed){armed=true;clear.textContent='برای تأیید دوباره بزن';setTimeout(()=>{armed=false;clear.textContent='خالی کردن سبد';},3000);return;}clear.disabled=true;try{for(const i of cart.items)await request(`/cart/${i.id}`,json('PATCH',{quantity:0}));updateCartCount();await renderCart();}catch(e){showError(e);clear.disabled=false;}});summary.append(clear);view.append(summary);
  }
  function mediaFromUrl(url){if(!url)return '';const id=String(url).match(/(\d+)$/)?.[1];return id?media(id):'';}
  function summaryLine(label,value,cls=''){const row=el('div','summary-line '+cls);row.append(el('span','',label),el('strong','',value));return row;}
  async function changeQty(id,qty){try{await request(`/cart/${id}`,json('PATCH',{quantity:Math.max(0,qty)}));state.couponDiscount=0;await renderCart();updateCartCount();}catch(e){showError(e);}}
  function empty(title,desc,action,handler){const box=el('div','empty-state');box.append(el('div','empty-icon','✧'),el('h2','',title),el('p','',desc),button(action,'primary-button',handler));return box;}
  async function renderCheckout(cart){
    try{state.shipping=(await request('/shipping')).methods;}catch(e){showError(e);return;}
    state.previous=state.screen;state.screen='checkout';navActive('cart');
    try{tg?.MainButton?.hide();tg?.BackButton?.show();}catch(_){}
    view.replaceChildren();view.className='view fade-in';view.append(section('اطلاعات ارسال','بازگشت به سبد',()=>setScreen('cart')));
    const form=el('form','checkout-form');const field=(label,name,placeholder,type='text')=>{const wrap=el('div','field');wrap.append(el('label','',label));const input=el('input');input.name=name;input.placeholder=placeholder;input.type=type;wrap.append(input);form.append(wrap);return input;};
    const name=field('نام و نام خانوادگی گیرنده','receiver_name','مثلاً نازنین احمدی');const phone=field('شماره تماس','phone','09xxxxxxxxx','tel');const address=el('div','field');address.append(el('label','','نشانی کامل'));const addressInput=el('textarea');addressInput.name='address';addressInput.placeholder='استان، شهر، خیابان، پلاک، واحد…';address.append(addressInput);form.append(address);
    const postal=field('کد پستی (اختیاری)','postal_code','۱۰ رقمی');const note=field('توضیحات سفارش (اختیاری)','note','مثلاً زمان مناسب تحویل');
    const ship=el('div','field');ship.append(el('label','','روش ارسال'));const select=el('select');state.shipping.forEach(m=>{const freeMin=state.meta?.settings?.free_shipping_min||0;const free=freeMin&&cart.subtotal-state.couponDiscount>=freeMin;const op=el('option','',`${m.title} · ${free?'رایگان':money(m.cost)+' تومان'}`);op.value=m.id;select.append(op);});ship.append(select);form.append(ship);
    const wrapPrice=state.meta?.settings?.gift_wrap_price;let wrapBox=null,giftText=null;
    if(wrapPrice!==null&&wrapPrice!==undefined){const gift=el('div','field');const label=el('label');wrapBox=el('input');wrapBox.type='checkbox';wrapBox.style.width='auto';label.append(wrapBox,` 🎁 بسته‌بندی کادویی (${wrapPrice?money(wrapPrice)+' تومان':'رایگان'})`);giftText=el('textarea');giftText.maxLength=300;giftText.placeholder='پیام تبریک روی کارت (اختیاری)';giftText.hidden=true;wrapBox.addEventListener('change',()=>{giftText.hidden=!wrapBox.checked;});gift.append(label,giftText);form.append(gift);}
    const summary=el('div','cart-summary');summary.append(summaryLine('جمع کالاها',`${money(cart.subtotal)} تومان`));summary.append(el('p','muted','مبلغ نهایی، تخفیف و هزینه ارسال هنگام ثبت سفارش در سرور محاسبه می‌شود.'));form.append(summary);
    form.append(button('ثبت سفارش و مشاهده اطلاعات پرداخت','primary-button',async()=>{}));form.querySelector('button').type='submit';form.addEventListener('submit',async e=>{e.preventDefault();const btn=form.querySelector('button[type="submit"]');btn.disabled=true;try{if(!state.checkoutKey)state.checkoutKey=(crypto.randomUUID?.()||`${Date.now()}_${Math.random().toString(36).slice(2)}`).replace(/[^A-Za-z0-9_-]/g,'_');const order=await request('/checkout',json('POST',{receiver_name:name.value,phone:phone.value,address:addressInput.value,postal_code:postal.value,note:note.value,shipping_id:Number(select.value),gift_wrap:!!wrapBox?.checked,gift_message:giftText?.value||'',coupon_code:state.coupon,idempotency_key:state.checkoutKey}));state.checkoutKey=null;state.coupon='';state.couponDiscount=0;showCreatedOrder(order);}catch(err){showError(err);btn.disabled=false;}});
    view.append(form);
  }
  function showCreatedOrder(order){
    state.screen='orders';state.previous='cart';navActive('cart');updateCartCount();try{tg?.MainButton?.hide();tg?.BackButton?.show();}catch(_){}
    view.replaceChildren();view.className='view fade-in';const box=el('div','empty-state');box.append(el('div','empty-icon','✓'),el('h2','',`سفارش شماره ${fa(order.id)} ثبت شد`),el('p','',`مبلغ نهایی ${money(order.total)} تومان است. برای نهایی شدن پرداخت، به اطلاعات کارت زیر و سپس ارسال فیش در گفت‌وگوی ربات نیاز داری.`));
    const settings=state.meta.settings;const card=el('div','cart-summary');card.append(summaryLine('شماره کارت',settings.card_number||'اطلاعات کارت ثبت نشده'));if(settings.card_holder)card.append(summaryLine('به نام',settings.card_holder));card.append(el('p','',settings.payment_instructions||'فیش پرداخت را در گفت‌وگوی ربات بفرست.'));
    const username=state.meta.bot?.username;
    if(username){card.append(button('📸 ارسال فیش در گفت‌وگوی ربات','primary-button',()=>{const link=`https://t.me/${encodeURIComponent(username)}?start=receipt_${order.id}`;if(tg?.openTelegramLink)tg.openTelegramLink(link);else location.href=link;}));}
    else{card.append(el('p','muted','برای ارسال فیش، گفت‌وگوی همین ربات را باز کن و در بخش سفارش‌ها، فیش این سفارش را انتخاب کن.'));}
    card.append(button('دیدن سفارش‌ها','secondary-button',()=>renderOrders()));view.append(box,card);
  }
  async function renderOrders(){
    state.screen='orders';navActive('cart');try{tg?.MainButton?.hide();}catch(_){}
    const d=await request('/orders');view.replaceChildren();view.className='view fade-in';view.append(section('سفارش‌های من','بازگشت',()=>setScreen('home')));
    if(!d.orders.length){view.append(empty('هنوز سفارشی نداری','بعد از ثبت سفارش، وضعیت آن را همین‌جا دنبال کن.','رفتن به فروشگاه',()=>setScreen('home')));return;}
    const labels={awaiting_payment:'در انتظار پرداخت',confirmed:'تایید شده',processing:'در حال آماده‌سازی',shipped:'ارسال شده',delivered:'تحویل شده',cancelled:'لغو شده'};const toggle=button(state.activeOrders?'✓ فقط سفارش‌های فعال':'فقط سفارش‌های فعال','chip'+(state.activeOrders?' active':''),()=>{state.activeOrders=!state.activeOrders;renderOrders().catch(showError);});toggle.style.marginBottom='10px';view.append(toggle);const shown=state.activeOrders?d.orders.filter(o=>!['delivered','cancelled'].includes(o.status)):d.orders;if(!shown.length)view.append(el('p','','سفارش فعالی نداری.'));shown.forEach(o=>{const card=el('article','order-card');const head=el('div','order-head');head.append(el('span','',`سفارش #${fa(o.id)}`),el('span','',`${money(o.total)} تومان`));card.append(head,el('span','order-status',labels[o.status]||o.status),el('p','',`وضعیت پرداخت: ${o.payment_status==='pending_review'?'فیش در حال بررسی':o.payment_status==='approved'?'تایید شده':o.payment_status==='rejected'?'فیش رد شده':o.payment_status==='cancelled'?'لغو شده':'منتظر فیش'}`));(o.items||[]).forEach(i=>card.append(el('p','',`${i.product_title} × ${fa(i.quantity)}`)));if(o.tracking_code){card.append(el('p','',`کد رهگیری: ${o.tracking_code}`));if(o.tracking_url)card.append(button('📮 پیگیری در سایت پست','secondary-button',()=>{if(tg?.openLink)tg.openLink(o.tracking_url);else window.open(o.tracking_url,'_blank');}));}if(o.status==='awaiting_payment'&&o.payment_status!=='pending_review'){const actions=el('div','order-actions');if(state.meta.bot?.username){actions.append(button('ارسال فیش در ربات','secondary-button',()=>{const link=`https://t.me/${encodeURIComponent(state.meta.bot.username)}?start=receipt_${o.id}`;if(tg?.openTelegramLink)tg.openTelegramLink(link);else location.href=link;}));}actions.append(button('لغو سفارش','text-button',async()=>{try{await request(`/orders/${o.id}/cancel`,{method:'POST'});toast('سفارش لغو شد و موجودی آزاد شد.');renderOrders();}catch(err){showError(err);}}));card.append(actions);}const again=button('🔁 خرید دوباره','secondary-button',async()=>{again.disabled=true;try{const r=await request(`/orders/${o.id}/reorder`,{method:'POST'});if(!r.added){toast('کالاهای این سفارش الان قابل خرید نیستند.');return;}updateCartCount();setScreen('cart');toast(r.skipped.length?`بعضی کالاها اضافه نشدند: ${r.skipped.join('، ')}`:'به سبد خرید اضافه شد.');}catch(err){showError(err);}finally{again.disabled=false;}});again.style.marginTop='10px';card.append(again);const copy=button('📋 کپی خلاصه سفارش','text-button',async()=>{const text=[`سفارش #${o.id}`,...(o.items||[]).map(i=>`${i.product_title} × ${i.quantity}`),`مبلغ: ${money(o.total)} تومان`].join('\n');try{await navigator.clipboard.writeText(text);toast('کپی شد.');}catch(_){toast('کپی روی این دستگاه ممکن نشد.');}});card.append(copy);view.append(card);});
  }
  async function renderFavorites(){
    const ids=[...state.favorites];view.replaceChildren();view.className='view fade-in';view.append(section('علاقه‌مندی‌ها','خانه',()=>setScreen('home')));if(!ids.length){view.append(empty('هنوز چیزی ذخیره نکردی','با لمس قلب روی هر محصول، آن را اینجا نگه دار.','دیدن محصولات',()=>loadProducts(null)));return;}const products=[];for(const id of ids){try{const p=await request(`/products/${id}`);products.push({...p,image_id:p.images?.[0]?.id});}catch(_){}}view.append(productGrid(products));
  }
  const giftLabels = {
    relaxed:{interest:'علاقه‌ها',occasion:'مناسبت',age:'گروه سنی'},
    recipient:{woman:'خانم',man:'آقا',girl:'دختربچه',boy:'پسربچه',any:'فرقی ندارد'},
    age:{child:'کودک',teen:'نوجوان','18_30':'۱۸ تا ۳۰ سال','31_50':'۳۱ تا ۵۰ سال', '50_plus':'بالای ۵۰ سال'},
    occasion:{valentine:'ولنتاین',graduation:'فارغ‌التحصیلی',teacher:'روز معلم و استاد',new_home:'خانه‌ی نو',newborn:'تولد نوزاد',birthday:'تولد',anniversary:'سالگرد',mother_father_day:'روز مادر یا پدر',yalda:'یلدا',nowruz:'نوروز',thanks:'تشکر',none:'بدون مناسبت'},
    interest:{travel:'سفر و طبیعت',car:'خودرو',pet:'حیوان خانگی',plant:'گل و گیاه',beauty:'زیبایی',fashion:'مد',home:'خانه',technology:'فناوری',sport:'ورزش',book_art:'کتاب و هنر',food:'خوراکی',game:'بازی'}
  };
  async function startGift(){
    try{
      if(!state.giftOptions)state.giftOptions=await request('/gift/options');
      state.giftAnswers={recipient:'any',age:'18_30',occasion:'none',interests:[],budget_max:null};
      state.giftResults=[];state.giftHasMore=false;state.giftOffset=0;state.giftRelaxed=[];state.giftStep=0;state.giftFree=false;state.screen='gift';render();
    }catch(err){showError(err);}
  }
  function giftRecipient(gender,age){
    const young=['child','teen'].includes(age);
    return gender==='woman'?(young?'girl':'woman'):gender==='man'?(young?'boy':'man'):'any';
  }
  async function giftFromText(text,btn){
    if(text.trim().length<2){toast('یک جمله بنویس.');return;}
    btn.disabled=true;
    try{
      const found=await request('/gift/parse',json('POST',{text}));
      if(!Object.keys(found).length){toast('متوجه نشدم؛ از گزینه‌ها انتخاب کن.');return;}
      Object.assign(state.giftAnswers,found);state.giftFree=true;
      if(!found.recipient){state.giftStep=0;toast('جنسیت را هم انتخاب کن.');render();}
      else if(!found.age){state.giftStep=1;render();}
      else await submitGift(0);
    }catch(err){showError(err);}finally{btn.disabled=false;}
  }
  function giftBack(){
    if(state.giftStep===5){state.giftStep=4;render();return;}
    if(state.giftStep>0){state.giftStep-=1;render();return;}
    state.screen='home';render();
  }
  function giftChoiceButton(label, selected, handler){
    return button(`${selected?'✓ ':''}${label}`,'chip'+(selected?' active':''),handler);
  }
  function renderGift(){
    view.replaceChildren();view.className='view fade-in';
    view.append(section('🎁 کادویاب هوشمند','بازگشت',giftBack));
    if(state.giftStep<5){
      const head=el('div','gift-progress');head.append(el('strong','',`مرحله ${fa(state.giftStep+1)} از ۵`));
      const track=el('div','gift-progress-track');const fill=el('span','');fill.style.width=`${(state.giftStep+1)*20}%`;track.append(fill);head.append(track);view.append(head);
      const titles=['جنسیتِ کسی که هدیه می‌گیرد؟','رنج سنی‌اش چقدر است؟','هدیه برای چه مناسبتی است؟','به چه چیزهایی علاقه دارد؟','بودجه‌ی تقریبی‌ات چقدر است؟'];
      const desc=['انتخاب کن، یا همه را در یک جمله بنویس.','بازه‌ی سنی را انتخاب کن.','مناسبت کمک می‌کند پیشنهادها دقیق‌تر شوند.','حداکثر ۳ مورد انتخاب کن؛ انتخاب علاقه اختیاری است.','بازه‌ها از قیمت کالاهای موجود همین فروشگاه ساخته شده‌اند.'];
      view.append(el('h2','gift-question',titles[state.giftStep]),el('p','muted gift-description',desc[state.giftStep]));
      const choices=el('div','gift-choices');
      const addOptions=(items,selected,fn)=>Object.entries(items||{}).forEach(([key,label])=>choices.append(giftChoiceButton(label,selected===key,()=>fn(key))));
      const gender={girl:'woman',boy:'man'}[state.giftAnswers.recipient]||state.giftAnswers.recipient;
      if(state.giftStep===0){addOptions(state.giftOptions.genders,gender,key=>{state.giftAnswers.recipient=key;state.giftStep=1;render();});}
      if(state.giftStep===1){addOptions(state.giftOptions.age_choices,state.giftAnswers.age,key=>{state.giftAnswers.age=key;state.giftAnswers.recipient=giftRecipient(gender,key);if(state.giftFree){submitGift(0);return;}state.giftStep=2;render();});}
      if(state.giftStep===2){addOptions(state.giftOptions.occasions,state.giftAnswers.occasion,key=>{state.giftAnswers.occasion=key;state.giftStep=3;render();});}
      if(state.giftStep===3){Object.entries(state.giftOptions.interests||{}).forEach(([key,label])=>{const selected=state.giftAnswers.interests.includes(key);choices.append(giftChoiceButton(label,selected,()=>{const arr=state.giftAnswers.interests.slice();if(arr.includes(key))arr.splice(arr.indexOf(key),1);else if(arr.length>=3){toast('حداکثر ۳ علاقه انتخاب کن.');return;}else arr.push(key);state.giftAnswers.interests=arr;renderGift();}));});}
      if(state.giftStep===4){(state.giftOptions.budgets||[]).forEach(option=>choices.append(giftChoiceButton(option.label,false,()=>{state.giftAnswers.budget_max=Number(option.value);submitGift(0);})));choices.append(giftChoiceButton('فرقی ندارد',state.giftAnswers.budget_max===null,()=>{state.giftAnswers.budget_max=null;submitGift(0);}));}
      view.append(choices);
      if(state.giftStep===0){const field=el('div','field gift-custom-budget');field.append(el('label','','✍️ یا در یک جمله بنویس'));const input=el('input');input.type='text';input.maxLength=300;input.placeholder='برای مامانم ۵۰ ساله، عاشق کتاب، تا ۵۰۰ هزار';const submit=button('پیشنهاد بده','primary-button',()=>giftFromText(input.value,submit));field.append(input,submit);view.append(field);}
      if(state.giftStep===3){const chosen=el('p','gift-selected',state.giftAnswers.interests.length?`انتخاب‌شده: ${state.giftAnswers.interests.map(x=>giftLabels.interest[x]).join('، ')}`:'هنوز علاقه‌ای انتخاب نشده است.');view.append(chosen,button('ادامه','primary-button',()=>{state.giftStep=4;render();}));}
      if(state.giftStep===4){const field=el('div','field gift-custom-budget');field.append(el('label','','یا مبلغ دلخواه را به تومان وارد کن'));const input=el('input');input.type='text';input.inputMode='decimal';input.placeholder='مثلاً ۵۰۰ هزار یا ۱.۵ میلیون';const submit=button('ثبت بودجه','primary-button',()=>{const amount=parseGiftBudget(input.value);if(amount===null){toast('مبلغ بودجه معتبر نیست.');return;}state.giftAnswers.budget_max=amount;submitGift(0);});field.append(input,submit);view.append(field);}
      const actions=el('div','gift-step-actions');actions.append(button(state.giftStep===0?'بازگشت به خانه':'⬅️ برگشت','secondary-button',giftBack),button('✖️ انصراف','text-button',()=>{state.screen='home';render();}));view.append(actions);
    }else{
      view.append(el('p','muted gift-description','پیشنهادها بر اساس موجودی، قیمت تنوع‌های قابل‌خرید و انتخاب‌ها مرتب شده‌اند.'));
      if(state.giftRelaxed.length){const note=el('p','gift-relaxed',`برای پیدا کردن گزینه، این شرط‌ها کنار گذاشته شد: ${state.giftRelaxed.map(x=>giftLabels.relaxed[x]||x).join('، ')}.`);view.append(note);}
      if(!state.giftResults.length){view.append(empty('محصول مناسبی پیدا نشد','با این مخاطب، بودجه و کالاهای موجود نتیجه‌ای نداریم. می‌توانی انتخاب‌ها یا بودجه را تغییر بدهی.','بودجه‌ی بیشتر',()=>{state.giftStep=4;render();}));}
      const grid=el('div','gift-result-list');
      state.giftResults.forEach(p=>{
        const card=el('article','gift-result-card');card.append(imgNode(media(p.image_id),p.title,'gift-result-image'));
        const info=el('div','gift-result-info');info.append(el('h3','',p.title),el('strong','',`${p.price_varies?'از ':''}${money(p.display_price)} تومان`));
        info.append(el('p','',Array.isArray(p.reasons)?p.reasons.join(' · '):''));
        const actions=el('div','gift-result-actions');
        actions.append(button('دیدن محصول','secondary-button',()=>openProduct(p.id)));
        const favoriteButton=button(state.favorites.has(p.id)?'♥ ذخیره‌شده':'♡ ذخیره','secondary-button',async()=>{if(state.favorites.has(p.id))return;favoriteButton.disabled=true;try{const d=await request(`/favorites/${p.id}`,{method:'POST'});if(d.favorite)state.favorites.add(p.id);else state.favorites.delete(p.id);toast(d.favorite?'به علاقه‌مندی‌ها اضافه شد.':'ذخیره انجام نشد.');renderGift();}catch(err){showError(err);favoriteButton.disabled=false;}});favoriteButton.disabled=state.favorites.has(p.id);actions.append(favoriteButton);
        info.append(actions);card.append(info);grid.append(card);
      });
      view.append(grid);
      view.append(giftExtras());
      if(state.giftHasMore)view.append(button('نمایش موارد بیشتر','secondary-button',()=>submitGift(state.giftOffset+5)));
      const controls=el('div','gift-step-actions');controls.append(button('🔄 شروع دوباره','secondary-button',startGift),button('💰 تغییر بودجه','secondary-button',()=>{state.giftStep=4;render();}));view.append(controls);
    }
  }
  function parseGiftBudget(value){
    let raw=String(value||'').trim().replace(/[۰-۹]/g,d=>String('۰۱۲۳۴۵۶۷۸۹'.indexOf(d))).replace(/[٠-٩]/g,d=>String('٠١٢٣٤٥٦٧٨٩'.indexOf(d))).replace(/[٬,،]/g,'').replace(/تومان|تومن/g,'').replace(/\s+/g,'');
    let mult=1;if(raw.includes('میلیون')){raw=raw.replace('میلیون','');mult=1000000;}else if(raw.includes('هزار')){raw=raw.replace('هزار','');mult=1000;}
    raw=raw.replace('٫','.').replace('/','.');if(!/^\d+(?:\.\d+)?$/.test(raw))return null;
    const amount=Math.round(Number(raw)*mult);return Number.isSafeInteger(amount)&&amount>=0&&amount<=1000000000?amount:null;
  }
  async function giftExtra(action,box){
    try{
      const d=await request('/gift/extra',json('POST',{action,answers:state.giftAnswers,previous:state.lastSurprise||null}));
      if(action==='surprise'&&d.items.length)state.lastSurprise=d.items[0].id;
      box.replaceChildren(el('h3','',action==='pack'?'🎀 پک کادوی پیشنهادی':'🎲 این چطور است؟'));
      if(!d.items.length)box.append(el('p','muted','با این بودجه و موجودی چیزی جور نشد.'));
      d.items.forEach(p=>box.append(button(`${p.title} · ${money(p.price)} تومان`,'secondary-button',()=>openProduct(p.id))));
      if(d.total)box.append(el('strong','',`جمع تقریبی: ${money(d.total)} تومان`));
    }catch(err){showError(err);}
  }
  function showReminders(box,items){
    box.replaceChildren(el('h3','','📅 یادآورهای من'));
    if(!items.length)box.append(el('p','muted','یادآوری نداری.'));
    items.forEach(r=>box.append(button(`🗑 ${r.name} · ${fa(r.day)} ${r.month}`,'secondary-button',async()=>{try{await request(`/gift/reminders/${r.id}`,{method:'DELETE'});showReminders(box,items.filter(x=>x.id!==r.id));}catch(err){showError(err);}})));
  }
  function giftExtras(){
    const wrap=el('div','gift-step-actions'),box=el('div','');box.style.display='grid';box.style.gap='8px';
    const field=el('div','field');field.append(el('label','','⏰ یادم بنداز (۷ روز قبل، با پیام ربات)'));
    const input=el('input');input.type='text';input.maxLength=80;input.placeholder='مامان ۱۵ مهر';
    const save=button('ثبت یادآور','secondary-button',async()=>{save.disabled=true;try{const d=await request('/gift/reminders',json('POST',{text:input.value,answers:state.giftAnswers}));input.value='';toast('یادآور ثبت شد.');showReminders(box,d.items);}catch(err){showError(err);}finally{save.disabled=false;}});
    field.append(input,save);
    wrap.append(button('🎀 پک کادو','secondary-button',()=>giftExtra('pack',box)),button('🎲 غافلگیرم کن','secondary-button',()=>giftExtra('surprise',box)),button('📅 یادآورها','text-button',async()=>{try{showReminders(box,(await request('/gift/reminders')).items);}catch(err){showError(err);}}));
    const all=el('div');all.append(wrap,box,field);return all;
  }
  async function submitGift(offset=0){
    if(state.giftBusy)return;state.giftBusy=true;toast('در حال پیدا کردن هدیه…');
    try{
      const body={...state.giftAnswers,offset};const data=await request('/gift/suggest',json('POST',body));
      if(offset===0)state.giftResults=[];
      state.giftResults.push(...(data.items||[]));state.giftHasMore=!!data.has_more;state.giftOffset=offset;state.giftRelaxed=data.relaxed||[];state.giftStep=5;state.screen='gift';render();
      if(!(data.items||[]).length&&offset===0)toast('با انتخاب‌های فعلی پیشنهادی پیدا نشد.');
    }catch(err){showError(err);}finally{state.giftBusy=false;}
  }
  function render(){
    updateHeader();
    backButton.onclick=()=>{if(state.screen==='product')setScreen(state.productFrom||'home');else if(state.screen==='checkout')setScreen('cart');else if(state.screen==='gift')giftBack();else setScreen('home');};
    ordersButton.onclick=()=>renderOrders().catch(showError);
    navActive(state.screen==='catalog'||state.screen==='product'?'catalog':state.screen);
    try{if(tg?.BackButton){if(state.screen==='home')tg.BackButton.hide();else tg.BackButton.show();}}catch(_){}
    try{if(tg?.MainButton){tg.MainButton.hide();tg.MainButton.offClick(mainButtonAction);if(state.screen==='cart'){tg.MainButton.setText('ادامه برای ثبت سفارش');tg.MainButton.show();tg.MainButton.onClick(mainButtonAction);}}}catch(_){}
    if(state.screen==='home')renderHome();else if(state.screen==='catalog')renderCatalog();else if(state.screen==='product')renderProduct();else if(state.screen==='cart')renderCart().catch(showError);else if(state.screen==='orders')renderOrders().catch(showError);else if(state.screen==='favorites')renderFavorites().catch(showError);else if(state.screen==='gift')renderGift();
  }
  function mainButtonAction(){if(state.screen==='cart'){const checkout=view.querySelector('[data-action="checkout"]');if(checkout)checkout.click();else renderCart().then(()=>view.querySelector('[data-action="checkout"]')?.click()).catch(showError);}}
  nav.addEventListener('click',e=>{const b=e.target.closest('[data-nav]');if(!b)return;const n=b.dataset.nav;if(n==='catalog')loadProducts(null);else if(n==='cart'){state.screen='cart';render();}else if(n==='favorites'){state.screen='favorites';render();}else{state.screen='home';render();}});
  // Telegram palette + merchant accent; re-run when the user switches theme.
  function applyTheme(){
    const root=document.documentElement,params=tg.themeParams||{};
    root.dataset.theme=tg.colorScheme==='dark'?'dark':'light';
    [['--bg','bg_color'],['--ink','text_color'],['--muted','hint_color'],['--paper','secondary_bg_color']].forEach(([v,k])=>{if(params[k])root.style.setProperty(v,params[k]);else root.style.removeProperty(v);});
    const brand=state.meta?.settings?.brand_color;if(brand)root.style.setProperty('--brand',brand);
  }
  async function boot(){
    try{
      if(!shopId)throw new Error('شناسه فروشگاه معتبر نیست.');
      if(!tg?.initData)throw new Error('برای استفاده از فروشگاه، آن را از داخل تلگرام باز کن.');
      tg.ready();tg.expand();try{tg.BackButton.show();tg.BackButton.onClick(()=>backButton.click());}catch(_){}
      const meta=await request('/meta');state.meta=meta;updateHeader();
      applyTheme();tg.onEvent?.('themeChanged',applyTheme);
      const fav=await request('/favorites');state.favorites=new Set((fav.items||[]).map(x=>x.id));
      updateCartCount();render();
    }catch(err){view.replaceChildren(empty('فروشگاه در دسترس نیست',err.message,'تلاش دوباره',boot));}
  }
  boot();
})();
