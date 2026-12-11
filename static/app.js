'use strict';
const $ = id => document.getElementById(id);
let state, csrf='', historyData, pending=false;
const requiredMeals = new Set();
let requiredHistory = [];
let requiredHistoryReady = false;
let requiredHistoryRequest = 0;

async function refreshRequiredHistory(){
 const request = ++requiredHistoryRequest;
 requiredHistoryReady = false;
 renderRequiredMeals();
 try {
   const data = await api('/api/history');
   if(request !== requiredHistoryRequest || !state) return;
   requiredHistory = data.confirmed_meals || [];
   requiredHistoryReady = true;
   renderRequiredMeals();
 } catch(error) {
   if(request === requiredHistoryRequest && state)
     renderRequiredMeals();
 }
}

function renderRequiredMeals(){
 if(!state) return;
 const recipes = state.recipes.filter(r=>!r.archived);
 const valid = new Set(recipes.map(r=>r.id));
 for(const id of requiredMeals)
   if(!valid.has(id)) requiredMeals.delete(id);

 const search = $('required-search').value.toLowerCase();
 const filter = $('required-filter').value;
 const reference = state.start || state.today;
 const last = new Map();

 for(const meal of requiredHistory){
   if(meal.recipe_id && meal.date < reference &&
      (!last.has(meal.recipe_id) || last.get(meal.recipe_id)<meal.date))
     last.set(meal.recipe_id,meal.date);
 }

 const age = id => last.has(id)
   ? (Date.parse(reference)-Date.parse(last.get(id)))/86400000
   : Infinity;

 let visible = recipes.filter(r=>{
   if(!r.title.toLowerCase().includes(search)) return false;
   if(filter==='never') return requiredHistoryReady && !last.has(r.id);
   if(filter==='overdue') return requiredHistoryReady && age(r.id)>=30;
   return true;
 });

 visible.sort((a,b)=>{
   if(filter==='oldest' && requiredHistoryReady && age(a.id)!==age(b.id))
     return age(a.id)>age(b.id)?-1:1;
   return a.title.localeCompare(b.title);
 });

 const list = $('required-list');
 list.replaceChildren();
 for(const recipe of visible){
   const label = el('label',undefined,'required-option');
   const input = el('input');
   input.type='checkbox';
   input.checked=requiredMeals.has(recipe.id);
   input.onchange=()=>{
     if(input.checked) requiredMeals.add(recipe.id);
     else requiredMeals.delete(recipe.id);
     $('required-count').textContent=requiredMeals.size+' selected';
   };
   const info = el('span',recipe.title);
   info.append(el('small',!requiredHistoryReady
     ? 'History unavailable or loading'
     : last.has(recipe.id)
       ? 'Last scheduled: '+formatDate(last.get(recipe.id))
       : 'Never scheduled'));
   label.append(input,info);
   list.append(label);
 }
 if(!visible.length) list.append(el('p','No matching meals.','quiet'));
 $('required-count').textContent=requiredMeals.size+' selected';
}

$('required-search').oninput=renderRequiredMeals;
$('required-filter').onchange=renderRequiredMeals;
$('required-clear').onclick=()=>{
 requiredMeals.clear();
 renderRequiredMeals();
};

function el(tag, text, className) { const e=document.createElement(tag); if(text!==undefined)e.textContent=text; if(className)e.className=className; return e; }
function message(text='',error=false){$('status').textContent=text;$('status').classList.toggle('error',error);}
async function api(path,data){
 const response=await fetch(new URL(path.replace(/^\//,''),new URL('.',window.location.href)),{method:data===undefined?'GET':'POST',headers:data===undefined?{}:{'Content-Type':'application/json','X-CSRF-Token':csrf},body:data===undefined?undefined:JSON.stringify(data)});
 const result=await response.json();
 if(!response.ok){if(response.status===401 && path!='/api/login'){showLogin();}throw new Error(result.error||'Request failed.');}return result;
}
async function run(fn){if(pending)return;pending=true;document.querySelectorAll('button').forEach(b=>{
    if(!b.closest('#confirm-dialog'))b.disabled=true;
});message('Saving…');try{await fn();message('Saved.');}catch(error){message(error.message,true);}finally{pending=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);}}
function showLogin(){$('login').hidden=false;$('application').hidden=true;$('password').focus();}
function view(name){for(const v of ['planner','recipes','history','prices'])$(v+'-view').hidden=v!==name;window.scrollTo(0,0);}
function formatDate(value,opts={month:'long',day:'numeric',year:'numeric'}){return new Intl.DateTimeFormat('en-US',{...opts,timeZone:'UTC'}).format(new Date(value+'T12:00:00Z'));}
function weekday(value){return new Date(value+'T12:00:00Z').getUTCDay();}
function eatOut(value){return weekday(value)===5 && Math.round((new Date(value+'T12:00:00Z')-new Date('2026-10-16T12:00:00Z'))/86400000)%14===0;}
function eligible(recipe,value,manual=false){const d=weekday(value);return !recipe.archived&&(manual||!eatOut(value))&&(!recipe.weekend||d===0||d===6)&&(recipe.taco?d===2:d!==2)&&(d!==4||recipe.crockpot)&&(d===4||!recipe.crockpot);}
function recipeFor(meal){return state.recipes.find(r=>r.id===meal.recipe_id)||meal.snapshot;}
function dinnerName(meal){return meal.snapshot?.title||recipeFor(meal)?.title||meal.special;}
async function load(start){state=await api('/api/state'+(start?'?start='+encodeURIComponent(start):''));csrf=state.csrf;$('login').hidden=true;$('application').hidden=false;if(!$('start').value)$('start').value=state.start||state.today;render();}
function render(){
 $('season').value=state.settings.season;
 if(document.activeElement!==$('cycle-budget'))$('cycle-budget').value=state.cycle_budget;
 ensureBudgetBeforeGenerate();
 refreshRequiredHistory();
 const present=state.meals.length>0;
 $('menu-section').hidden=!present;$('shopping-section').hidden=!state.saved;$('empty').hidden=present;
 $('regenerate').hidden=!state.saved||state.confirmed;
 $('confirm-menu').hidden=!state.saved;
 $('confirm-menu').textContent=state.confirmed?'Unconfirm Menu':'Confirm Menu';
 $('menu-status').hidden=!state.saved;
 $('menu-status').textContent=state.confirmed
   ?'Confirmed — Included in your 21-day rotation'
   :'Draft — Not included in your dinner rotation';
$('overlap-note').hidden=!present||state.saved;
 $('generate').firstChild.textContent=state.saved?'Open saved menu ':'Generate 2 Weeks ';
 if(present){const end=new Date(state.start+'T12:00:00Z');end.setUTCDate(end.getUTCDate()+13);const last=end.toISOString().slice(0,10);$('menu-range').textContent=formatDate(state.start)+' – '+formatDate(last);$('shopping-title').textContent='Shopping List — '+formatDate(state.start,{month:'short',day:'numeric'})+'–'+formatDate(last,{month:'short',day:'numeric'});renderMeals();}
 renderGroceries();renderRecipes();renderPrices();
}
function renderMeals(){
 $('meals').replaceChildren();
 for(const m of state.meals){const row=el('div',undefined,'meal-row');row.dataset.date=m.date;
 const date=el('div',undefined,'meal-date');date.append(el('strong',formatDate(m.date,{weekday:'long'})),el('span',formatDate(m.date,{month:'long',day:'numeric',year:'numeric'})));
 const info=el('div');info.append(el('div',dinnerName(m),'meal-title'+(!m.recipe_id?' meal-special':'')));
 const tags=[];
 if(weekday(m.date)===2)tags.push('Taco Tuesday');
 if(weekday(m.date)===4)tags.push('Crockpot Thursday');
 else if(recipeFor(m)?.crockpot)tags.push('🥘 Crockpot');
 if(m.manual)tags.push('Your pick');
 for(const tag of tags)info.append(el('span',tag,'tag'));
 row.append(date,info);
 if(state.saved&&!state.confirmed){const b=el('button','Change','text-button');b.type='button';b.setAttribute('aria-label','Change dinner for '+m.date);b.addEventListener('click',()=>editMeal(row,m,b));row.append(b);}
 $('meals').append(row);
 }
}
function editMeal(row,meal,button){
 const prior=row.querySelector('.meal-edit');if(prior){prior.remove();button.setAttribute('aria-expanded','false');return;}
 button.setAttribute('aria-expanded','true');
 const form=el('form',undefined,'meal-edit'),select=el('select');select.id='meal-'+meal.date;select.setAttribute('aria-label','Dinner for '+meal.date);
 const label=el('label','Choose an eligible dinner');label.htmlFor=select.id;form.append(label);
 for(const special of ['Eat Out','Fend for Yourself']){
   const o=el('option',special);
   o.value=special;
   select.append(o);
 }
 for(const r of state.recipes.filter(r=>eligible(r,meal.date,true)).sort((a,b)=>a.title.localeCompare(b.title))){const o=el('option',r.title);o.value=r.id;select.append(o);}
 select.value=meal.recipe_id||meal.special||'Eat Out';
 const save=el('button','Save dinner');
 const surprise=el('button','🎲 Surprise Me','secondary');
 surprise.type='button';
 surprise.setAttribute('aria-label','Choose another eligible dinner automatically');
 surprise.onclick=()=>run(()=>surpriseMeal(meal));
 const cancel=el('button','Cancel','text-button');
 cancel.type='button';
 cancel.onclick=()=>{
   form.remove();
   button.focus();
   button.setAttribute('aria-expanded','false');
 };
 form.append(select,save,surprise,cancel);
 form.onsubmit=e=>{e.preventDefault();run(async()=>{await api('/api/meal',{start:state.start,date:meal.date,recipe_id:Number.isFinite(Number(select.value))?Number(select.value):null,
    special:Number.isFinite(Number(select.value))?null:select.value});await load(state.start);});};row.append(form);select.focus();
}
async function surpriseMeal(meal){
 const history=await api('/api/history');
 const used=new Set(
   state.meals
     .filter(m=>m.date!==meal.date && m.recipe_id)
     .map(m=>m.recipe_id)
 );
 const eligibleRecipes=state.recipes.filter(r=>
   eligible(r,meal.date,true) && r.id!==meal.recipe_id &&
   !(history.confirmed_meals||[]).some(m=>
     m.recipe_id===r.id && m.date!==meal.date &&
     Math.abs(Date.parse(m.date)-Date.parse(meal.date))/86400000<21
   )
 );
 if(!eligibleRecipes.length){
   throw new Error('No other eligible dinner satisfies the 21-day rotation.');
 }
 let choices=eligibleRecipes.filter(r=>!used.has(r.id));
 if(!choices.length)
   throw new Error('No other dinner satisfies your rotation rules.');

 const target=Date.parse(meal.date+'T12:00:00Z');
 const nearby=(history.confirmed_meals||[]).filter(m=>{
   const distance=Math.abs(
     Date.parse(m.date+'T12:00:00Z')-target
   )/86400000;
   return m.date!==meal.date && distance<=60;
 });
 const ranked=choices.map(recipe=>{
   let score=0;
   for(const previous of nearby){
     if(previous.recipe_id!==recipe.id)continue;
     const days=Math.abs(
       Date.parse(previous.date+'T12:00:00Z')-target
     )/86400000;
     score+=days<=7?100:days<=14?60:days<=30?30:10;
   }
   if(recipe.cost==='higher')score+=2;
   return {recipe,score};
 }).sort((a,b)=>a.score-b.score);

 const minimum=ranked[0].score;
 const best=ranked.filter(x=>x.score<=minimum+2);
 const choice=best[Math.floor(Math.random()*best.length)].recipe;
 await api('/api/meal',{
   start:state.start,
   date:meal.date,
   recipe_id:choice.id,
   special:null
 });
 await load(state.start);
}

async function saveGroceries(edits){await api('/api/groceries',{start:state.start,edits});await load(state.start);}
function changeEdits(fn){const edits=structuredClone(state.grocery_edits);fn(edits);return saveGroceries(edits);}

function groceryCoverageReason(item,prices,edits){
 if(item.id?.startsWith('manual:')){
   return 'Manually added item: no automatic cost is available. This item is not included in the estimate.';
 }
 if(item.alternative_estimates?.length){
   const options=item.alternative_estimates.map(x=>
     x.name+': '+(
       x.estimated_cost!=null
         ? '$'+Number(x.estimated_cost).toFixed(2)
         : x.unit_price!=null
           ? '$'+Number(x.unit_price).toFixed(2)+' per '+x.unit+
             ' (total not known)'
           : 'no price saved'
     )
   );
   return 'Choose which alternative you will buy. Possible prices: '+
     options.join(' OR ')+'. Neither is included in the subtotal.';
 }
 const price=prices?.[item.id];
 if(!price){
   return 'Missing saved price. Open Prices and enter a price and its unit.';
 }
 if(Object.prototype.hasOwnProperty.call(
   edits?.overrides||{},item.id
 )){
   return 'The grocery amount was manually changed. The planner cannot yet recalculate the price for that custom amount.';
 }
 if(item.estimate_incomplete){
   return 'The recipe amount has missing or non-numeric details. Review the ingredient amounts in Manage Recipes.';
 }
 const components=item.components||{};
 const families=Object.keys(components).filter(
   k=>Number.isFinite(Number(components[k]))
 );
 if(families.length!==1){
   return 'The total quantity is missing or uses different measurement types. Review the ingredient amounts in Manage Recipes.';
 }
 const unitFamily={
   count:'count',dozen:'count',
   cans:'cans',boxes:'boxes',bags:'bags',
   packs:'packs',loaves:'loaves',sticks:'sticks',
   lbs:'weight',oz:'weight',
   g:'metric_weight',kg:'metric_weight',
   ml:'metric_volume',l:'metric_volume',
   cups:'volume',tbsp:'volume',tsp:'volume',
   gallons:'volume'
 };
 if(unitFamily[price.unit]!==families[0]){
   return 'Measurement mismatch: recipe uses '+
     families[0].replaceAll('_',' ')+
     ', but your saved price is per '+price.unit+
     '. Use a matching price unit or correct the recipe amount.';
 }
 return 'Price exists, but the amount could not be calculated. Review the recipe quantity and saved price.';
}


function recipesNeedingAmountFixes(){
 const problems=new Map();
 const recipes=state.recipes||[];

 for(const item of state.groceries||[]){
   if(item.excluded || item.id?.startsWith('manual:'))continue;
   if(item.estimated_cost!=null)continue;
   if(item.alternative_estimates?.length)continue;

   // A missing price by itself needs Prices, not a recipe edit.
   const hasComponents=Object.keys(item.components||{}).length===1;
   if(!item.estimate_incomplete && hasComponents)continue;

   for(const source of item.sources||[]){
     const matches=recipes.filter(r=>r.title===source.recipe);
     // Never guess which recipe to edit if names are ambiguous.
     if(matches.length!==1)continue;

     const recipe=matches[0];
     if(!problems.has(recipe.id)){
       problems.set(recipe.id,{recipe,issues:new Set()});
     }
     problems.get(recipe.id).issues.add(
       item.name+' — '+(source.ingredient||item.quantity||'amount missing')
     );
   }
 }
 return [...problems.values()]
   .sort((a,b)=>a.recipe.title.localeCompare(b.recipe.title));
}

function renderQuickRecipeFixes(panel){
 const prior=document.getElementById('quick-recipe-fixes');
 if(prior){
   prior.remove();
   return;
 }

 const section=el('section',undefined,'quick-recipe-fixes');
 section.id='quick-recipe-fixes';
 section.append(el('h3','Quick Fix Recipe Amounts'));
 section.append(el(
   'p',
   'Edit ingredient lines for several recipes here. '+
   'Only recipes you actually change will be saved. '+
   'Use Prices for items that only need a price.',
   'quiet'
 ));

 const entries=recipesNeedingAmountFixes();
 if(!entries.length){
   section.append(el(
     'p',
     'No recipes with missing or unclear ingredient amounts were matched. '+
     'Check the remaining price and unit warnings below.'
   ));
   panel.append(section);
   return;
 }

 const fields=[];
 for(const {recipe,issues} of entries){
   const card=el('div',undefined,'quick-recipe-card');
   const heading=el('h4',recipe.title);
   const issue=el(
     'p',
     'Check: '+[...issues].join(' | '),
     'quick-recipe-issues'
   );
   const label=el('label','Recipe ingredients');
   const textarea=el('textarea');
   textarea.rows=Math.min(
     14,
     Math.max(5,recipe.ingredient_text.split('\n').length+1)
   );
   textarea.maxLength=30000;
   textarea.value=recipe.ingredient_text;
   textarea.id='quick-ingredients-'+recipe.id;
   label.htmlFor=textarea.id;

   const open=el('button','Open full recipe','text-button');
   open.type='button';
   open.onclick=()=>{
     if(textarea.value!==recipe.ingredient_text &&
        !window.confirm(
          'Unsaved changes in this quick editor will be lost. Continue?'
        ))return;
     view('recipes');
     editRecipe(recipe);
   };

   card.append(heading,issue,label,textarea,open);
   section.append(card);
   fields.push({recipe,textarea});
 }

 const save=el('button','Save all changed recipes');
 save.type='button';
 save.onclick=()=>run(async()=>{
   const changes=fields.filter(
     x=>x.textarea.value!==x.recipe.ingredient_text
   );

   if(!changes.length){
     message('No recipe changes to save.');
     return;
   }

   // Validate every editor before saving anything.
   for(const {recipe,textarea} of changes){
     if(!textarea.value.trim() || textarea.value.length>30000){
       throw new Error(
         'Check ingredient text for '+recipe.title+'.'
       );
     }
   }

   // Uses the existing validated recipe-saving endpoint.
   // Saves one recipe at a time; a failure stops subsequent saves.
   // Previously saved recipes remain saved if a later one fails.
   let saved=0;
   try{
     for(const {recipe,textarea} of changes){
       await api('/api/recipes',{
         id:recipe.id,
         title:recipe.title,
         ingredient_text:textarea.value,
         instructions:recipe.instructions||'',
         taco:!!recipe.taco,
         crockpot:!!recipe.crockpot,
         weekend:!!recipe.weekend,
         cost:recipe.cost
       });
       recipe.ingredient_text=textarea.value;
       saved++;
     }
   }catch(error){
     throw new Error(
       saved+' recipe(s) saved. The remaining edits are still '+
       'in this editor. '+error.message
     );
   }

   await load(state.start);
   message(saved+' recipe(s) updated. Grocery costs recalculated.');
 });

 section.append(save);
 panel.append(section);
}

function renderCostCoverage(){
 const groceries=state.groceries||[];
 const included=groceries.filter(item=>!item.excluded);
 const missing=included.filter(
   item=>item.estimated_cost===null||
         item.estimated_cost===undefined
 );
 const priced=included.length-missing.length;
 const estimatedPackages=included.filter(item=>{
   const price=state.prices?.[item.id];
   const parts=item.components||{};
   return item.estimated_cost!=null &&
     price?.unit==='count' &&
     !item.estimate_incomplete &&
     Object.keys(parts).length===1 &&
     ['volume','metric_volume','weight','metric_weight']
       .includes(Object.keys(parts)[0]);
 });

 const target=$('budget-summary');

 if(!target)return;
 if(estimatedPackages.length){
   target.textContent+=' · '+
     estimatedPackages.length+
     ' item(s) estimated as one full package; sizes not verified.';
 }


 // The subtotal is a lower bound, not a full grocery estimate,
 // whenever unpriced items remain.
 if(missing.length){
   if(!target.textContent.startsWith('PARTIAL ESTIMATE')){
     target.textContent='PARTIAL ESTIMATE — '+
       target.textContent;
   }
 }

 let panel=document.getElementById('grocery-cost-coverage');
 if(!panel){
   panel=el('details',undefined,'cost-coverage');
   panel.id='grocery-cost-coverage';
   target.after(panel);
   panel.open=true;
 }

 const wasOpen=panel.open;
 panel.replaceChildren();

 const summary=el('summary',
   missing.length
     ? '⚠ '+missing.length+
       ' grocery items need pricing information'
     : '✓ All included grocery items have estimated costs'
 );
 panel.append(summary);

 const explanation=el(
   'p',
   priced+' of '+included.length+
   ' included items calculated. '+
   (missing.length
     ? 'The subtotal does NOT include the '+missing.length+
       ' missing costs, so it is NOT your full grocery bill.'
     : 'The subtotal includes all currently listed items.'),
   'coverage-explanation'
 );
 panel.append(explanation);

 if(missing.length){
   const pricesButton=el('button','Open Prices','secondary');
   pricesButton.type='button';
   pricesButton.onclick=()=>view('prices');
   panel.append(pricesButton);

   const quickButton=el(
     'button','Bulk Edit All Recipes','secondary'
   );
   quickButton.type='button';
   quickButton.classList.add('quick-fix-trigger');
   quickButton.onclick=openBulkRecipeEditor;
   panel.append(quickButton);

   const list=el('div',undefined,'coverage-list');
   const purchaseEditors=[];
   for(const item of missing){
     const entry=el('div',undefined,'coverage-item');
     entry.append(el('strong',item.name));
     entry.append(el(
       'p','Shopping amount: '+
       (item.quantity||'not provided'),
       'coverage-quantity'
     ));
     entry.append(el(
       'p',
       groceryCoverageReason(
         item,state.prices||{},state.grocery_edits||{}
       ),
       'coverage-reason'
     ));

     const recipes=[...new Set(
       (item.sources||[]).map(x=>x.recipe).filter(Boolean)
     )];
     if(recipes.length){
       entry.append(el(
         'p','Needed for: '+recipes.join(', '),
         'coverage-recipes'
       ));
     }
     const linked=new Set();
     for(const source of item.sources||[]){
       const matches=(state.recipes||[]).filter(
         r=>r.title===source.recipe
       );
       if(matches.length!==1 || linked.has(matches[0].id))
         continue;
       const recipe=matches[0];
       linked.add(recipe.id);

       const edit=el(
         'button','Edit '+recipe.title,'text-button'
       );
       edit.type='button';
       edit.onclick=()=>{
         view('recipes');
         editRecipe(recipe);
       };
       entry.append(edit);
     }
     const price=state.prices?.[item.id];

     if(price &&
        !item.id.startsWith('manual:') &&
        !item.alternative_estimates?.length){

       const editor=el(
         'div',undefined,'bulk-quantity-editor'
       );

       const label=el(
         'label','How many '+price.unit+' are you buying?'
       );

       const input=el('input');
       input.type='number';
       input.min='0.01';
       input.step='any';
       input.inputMode='decimal';
       input.placeholder='Purchase quantity';

       const previous=
         state.grocery_edits?.overrides?.[item.id]||'';

       const match=previous.match(
         /^([0-9.]+)\s+([A-Za-z]+)$/
       );

       if(match && match[2]===price.unit)
         input.value=match[1];

       label.append(input);
       editor.append(label);
       entry.append(editor);

       purchaseEditors.push({
         item,input,unit:price.unit
       });
     }

     list.append(entry);
   }
   panel.append(list);

   if(purchaseEditors.length){
     const button=el(
       'button','Save Shopping Quantities','secondary'
     );
     button.type='button';

     button.onclick=()=>run(async()=>{
       const edits=structuredClone(state.grocery_edits);
       let changed=0;

       for(const {item,input,unit} of purchaseEditors){
         if(!input.value.trim())continue;

         const value=Number(input.value);

         if(!Number.isFinite(value)||value<=0)
           throw new Error('Enter a positive quantity.');

         edits.overrides[item.id]=
           String(value)+' '+unit;

         changed++;
       }

       if(!changed)
         throw new Error(
           'Enter at least one purchase quantity.'
         );

       await api('/api/groceries',{
         start:state.start,
         edits
       });

       await load(state.start);
     });

     panel.append(button);
   }
 }
 panel.open=wasOpen;
}

function renderGroceries(){
 $('groceries').replaceChildren();$('excluded').replaceChildren();
 const subtotal=Number(state.priced_subtotal||0);
 const budget=Number(state.cycle_budget||0);
 const missing=Number(state.unestimated_items||0);
 $('budget-summary').textContent=
   'Priced grocery subtotal: $'+subtotal.toFixed(2)+
   ' · Budget: $'+budget.toFixed(2)+
   (missing
     ? ' · '+missing+' item(s) not fully priced. Total is incomplete.'
     : subtotal<=budget
       ? ' · Remaining: $'+(budget-subtotal).toFixed(2)
       : ' · Over budget: $'+(subtotal-budget).toFixed(2));
 const groups=new Map();for(const item of state.groceries){if(item.excluded){const row=el('div',undefined,'grocery-row');row.append(el('span',item.name));const restore=el('button','Include again','text-button');restore.onclick=()=>run(()=>changeEdits(e=>e.excluded=e.excluded.filter(id=>id!==item.id)));row.append(restore);$('excluded').append(row);continue;}
 if(!groups.has(item.category))groups.set(item.category,[]);groups.get(item.category).push(item);}
 for(const [category,items] of groups){const section=el('section',undefined,'grocery-group');section.append(el('h3',category));for(const item of items){const row=el('div',undefined,'grocery-row'+(item.checked?' checked':'')),check=el('input');check.type='checkbox';check.checked=!!item.checked;check.id='grocery-'+encodeURIComponent(item.id);check.setAttribute('aria-label','Bought '+item.name);
 check.onchange=()=>run(()=>changeEdits(e=>{if(item.id.startsWith('manual:'))e.additions.find(x=>x.id===item.id).checked=check.checked;else e.checked=check.checked?[...new Set([...e.checked,item.id])]:e.checked.filter(id=>id!==item.id);}));
 const label=el('label');label.append(el('span',item.name,'item-name'));label.htmlFor=check.id;label.append(el('span',item.quantity+(item.note?' · '+item.note:'')));
 if(item.sources?.length){
   const sources=el('div',undefined,'ingredient-sources');
   sources.append(el('span','Needed for:','source-heading'));
   for(const source of item.sources){
     const line=el('div',undefined,'source-entry');
     line.append(el('strong',source.recipe));
     line.append(el('span',
       ' · '+formatDate(source.date,{month:'short',day:'numeric'})
       +' · '+source.ingredient
     ));
     sources.append(line);
   }
   label.append(sources);
 }
 if(item.estimated_cost!==null && item.estimated_cost!==undefined)
   label.append(el('span',
      'Estimated $'+Number(item.estimated_cost).toFixed(2),
      'estimated-price'));
 if(item.budget_choice){
   label.append(el('span',
     'Budgeted higher option: '+item.budget_choice+
     ' — $'+Number(item.estimated_cost).toFixed(2),
     'purchase-estimate-note'));
 }
 if(item.alternative_estimates?.length){
   const options=item.alternative_estimates.map(option=>{
     if(option.estimated_cost!==null &&
        option.estimated_cost!==undefined){
       return option.name+': $'+
         Number(option.estimated_cost).toFixed(2);
     }
     if(option.unit_price!==null &&
        option.unit_price!==undefined){
       return option.name+': $'+
         Number(option.unit_price).toFixed(2)+
         ' per '+(option.unit==='count'?'item':option.unit)+
         ' (quantity not fully priced)';
     }
     return option.name+': price not set';
   });
   label.append(el(
     'span',
     options.join(' OR '),
     'alternative-price'
   ));
 }
 const savedPrice=state.prices?.[item.id];
 const parts=item.components||{};
 const packageEstimate=(
   item.estimated_cost!=null &&
   savedPrice?.unit==='count' &&
   !item.estimate_incomplete &&
   Object.keys(parts).length===1 &&
   ['volume','metric_volume','weight','metric_weight']
     .includes(Object.keys(parts)[0])
 );
 if(packageEstimate){
   label.append(el(
     'span',
     'Estimated cost of 1 full package. '+
     'Package capacity is not known; check whether one is enough.',
     'package-estimate-note'
   ));
 }
 if(item.cost_assumption){
   label.append(el(
     'span',
     item.cost_assumption+
       ' — use Have it if already stocked.',
     'purchase-estimate-note'
   ));
 }

 const edit=el('button','Edit','text-button');
 edit.setAttribute('aria-label','Edit quantity for '+item.name);edit.onclick=()=>groceryEditor(section,row,item);
 const remove=el('button',item.id.startsWith('manual:')?'Remove':'Have it','text-button');remove.setAttribute('aria-label',(item.id.startsWith('manual:')?'Remove ':'Already have ')+item.name);remove.onclick=()=>run(()=>changeEdits(e=>{if(item.id.startsWith('manual:'))e.additions=e.additions.filter(x=>x.id!==item.id);else e.excluded=[...new Set([...e.excluded,item.id])];}));row.append(check,label,edit,remove);section.append(row);}$('groceries').append(section);}
 $('excluded-details').hidden=!state.grocery_edits?.excluded.length;
 renderCostCoverage();
}
function groceryEditor(section,row,item){
 if(row.nextSibling?.classList?.contains('grocery-editor'))return;
 const form=el('form',undefined,'grocery-editor');const input=el('input');input.value=item.quantity;input.maxLength=200;input.setAttribute('aria-label','Quantity for '+item.name);const save=el('button','Save amount');const cancel=el('button','Cancel','text-button');cancel.type='button';cancel.onclick=()=>form.remove();form.append(input,save,cancel);row.after(form);input.focus();form.onsubmit=e=>{e.preventDefault();run(()=>changeEdits(edits=>{if(item.id.startsWith('manual:'))edits.additions.find(x=>x.id===item.id).quantity=input.value||'amount not specified';else edits.overrides[item.id]=input.value||'amount not specified';}));};
}

function ensureBulkRecipeButton(){
 const list=$('recipe-list');
 if(document.getElementById('bulk-edit-recipes'))return;

 const button=el('button','Bulk Edit All Recipe Ingredients');
 button.id='bulk-edit-recipes';
 button.type='button';
 button.onclick=openBulkRecipeEditor;
 list.before(button);
}

function openBulkRecipeEditor(){
 view('recipes');
 closeRecipe();

 const list=$('recipe-list');
 const old=document.getElementById('bulk-recipe-editor');
 if(old){
   old.scrollIntoView({block:'start'});
   return;
 }

 const recipes=(state.recipes||[])
   .filter(r=>!r.archived)
   .sort((a,b)=>a.title.localeCompare(b.title));

 if(!recipes.length){
   message('No active recipes to edit.',true);
   return;
 }

 const section=el('section',undefined,'bulk-recipe-editor');
 section.id='bulk-recipe-editor';

 section.append(el(
   'h2','Bulk Edit All Recipe Ingredients'
 ));

 section.append(el(
   'p',
   'All '+recipes.length+' active recipes are open below. '+
   'Edit as many ingredient lists as you need, then save once. '+
   'Only changed recipes will be updated.',
   'quiet'
 ));

 const fields=[];

 for(const recipe of recipes){
   const card=el('div',undefined,'bulk-recipe-card');

   const label=el('label',recipe.title);
   label.classList.add('bulk-recipe-label');

   const textarea=el('textarea');
   textarea.value=recipe.ingredient_text;
   textarea.rows=Math.max(
     4,
     Math.min(
       15,
       recipe.ingredient_text.split('\n').length+1
     )
   );
   textarea.maxLength=30000;
   textarea.id='bulk-recipe-'+recipe.id;

   label.htmlFor=textarea.id;
   card.append(label,textarea);

   section.append(card);
   fields.push({recipe,textarea});
 }

 const actions=el('div',undefined,'bulk-recipe-actions');
 const save=el('button','Save All Changes');
 save.type='button';

 const cancel=el('button','Cancel','text-button');
 cancel.type='button';

 const changes=()=>fields.filter(
   ({recipe,textarea})=>
     textarea.value!==recipe.ingredient_text
 );

 cancel.onclick=()=>{
   if(changes().length && !window.confirm(
     'Discard unsaved ingredient changes?'
   ))return;

   section.remove();
   list.hidden=false;
 };

 save.onclick=()=>run(async()=>{
   const changed=changes();

   if(!changed.length){
     message('No ingredient changes to save.');
     return;
   }

   const payload=changed.map(({recipe,textarea})=>({
     id:recipe.id,
     expected_text:recipe.ingredient_text,
     ingredient_text:textarea.value
   }));

   for(const item of payload){
     if(!item.ingredient_text.trim()){
       throw new Error(
         'Ingredient lists cannot be empty.'
       );
     }
   }

   // ONE API call. The server saves everything in
   // ONE transaction or rejects everything.
   const result=await api(
     '/api/recipes/bulk',
     {recipes:payload}
   );

   section.remove();
   list.hidden=false;

   await load(state.start);
   view('planner');

   message(
     result.updated+' recipes permanently updated.'
   );
 });

 actions.append(save,cancel);
 section.append(actions);

 list.before(section);
 list.hidden=true;

 section.scrollIntoView({block:'start'});
}

function renderRecipes(){
 ensureBulkRecipeButton();
 $('recipe-list').replaceChildren();for(const r of state.recipes.filter(r=>!r.archived)){
 const card=el('div',undefined,'recipe-card'),info=el('div');info.append(el('h3',r.title));const flags=[r.taco?'Taco Tuesday':null,r.crockpot?'Crockpot':null,r.weekend?'Weekend only':null,{budget:'Budget',moderate:'Moderate',higher:'Higher Cost'}[r.cost]].filter(Boolean);flags.forEach(f=>info.append(el('span',f,'tag')));if(r.review)info.append(el('p',r.review,'review'));const edit=el('button','Edit','text-button');edit.setAttribute('aria-label','Edit '+r.title);edit.onclick=()=>editRecipe(r);card.append(info,edit);$('recipe-list').append(card);}
}
function editRecipe(r){
 $('recipe-form').reset();$('recipe-id').value=r?.id||'';$('editor-title').textContent=r?'Edit recipe':'Add recipe';$('recipe-title').value=r?.title||'';$('ingredient-text').value=r?.ingredient_text||'';$('instructions').value=r?.instructions||'';for(const flag of ['taco','crockpot','weekend'])$(flag).checked=!!r?.[flag];$('cost').value=r?.cost||'moderate';$('archive-recipe').hidden=!r;$('recipe-form').hidden=false;$('recipe-list').hidden=true;$('recipe-title').focus();
}
function closeRecipe(){$('recipe-form').hidden=true;$('recipe-list').hidden=false;}
async function confirmAction(title,text,button='Continue'){
 $('confirm-title').textContent=title;$('confirm-text').textContent=text;$('confirm-yes').textContent=button;const d=$('confirm-dialog');d.returnValue='cancel';d.showModal();return new Promise(resolve=>d.addEventListener('close',()=>resolve(d.returnValue==='yes'),{once:true}));
}
function updatePriceFilter(){
 const rows=[...$('price-list').querySelectorAll('.price-row')];
 const filter=$('price-filter').value;
 let missing=0,visible=0;
 for(const row of rows){
   const blank=row.querySelector('.price-value').value.trim()==='';
   if(blank)missing++;
   row.classList.toggle('missing-price',blank);
   row.hidden=filter==='missing'?!blank:filter==='priced'?blank:false;
   if(!row.hidden)visible++;
 }
 $('price-coverage').textContent=
   missing+' missing prices · '+(rows.length-missing)+
   ' of '+rows.length+' ingredients priced';
 $('price-coverage').classList.toggle('price-warning',missing>0);
 $('price-filter-empty').hidden=visible>0;
}

$('price-filter').onchange=updatePriceFilter;

async function acknowledgeMissingPrices(){
 const missing=(state.catalog||[]).filter(i=>
   state.prices?.[i.id]?.price==null
 );
 if(!missing.length)return true;
 return await confirmAction(
   'Missing ingredient prices',
   missing.length+' ingredients have no saved price. '
   +'Your grocery estimate may be incomplete. '
   +'You can continue or cancel and update Prices first.',
   'Generate Anyway'
 );
}


function renderPrices(){
 const list=$('price-list');
 list.replaceChildren();
 for(const item of state.catalog||[]){
   const row=el('div',undefined,'price-row');
   row.dataset.id=item.id;
   const name=el('label',item.name);
   const price=el('input');
   price.type='text';
   price.min='0';
   price.max='100000';
   price.step='0.01';
   price.inputMode='decimal';
   price.placeholder='Price';
   price.className='price-value';
   price.id='price-'+encodeURIComponent(item.id);
   name.htmlFor=price.id;
   price.value=state.prices?.[item.id]?.price??'';
   const unit=el('select');
   unit.className='price-unit';
   unit.setAttribute('aria-label','Price unit for '+item.name);
   for(const value of [
     'count','dozen','lbs','oz','g','kg','ml','l','gallons','cups','tbsp','tsp',
     'cans','boxes','bags','packs','loaves'
   ]){
     const option=el('option',
       value==='count'?'each':value);
     option.value=value;
     unit.append(option);
   }
   unit.value=state.prices?.[item.id]?.unit||
     item.suggested_unit||'count';
   const packageQty=el('input');
 packageQty.type='text';
 packageQty.min='0.001';
 packageQty.step='any';
 packageQty.inputMode='decimal';
 packageQty.placeholder='Package size';
 packageQty.className='package-quantity';
 packageQty.setAttribute('aria-label','Package size for '+item.name);
 packageQty.value=state.prices?.[item.id]?.package_quantity??'';

 const packageUnit=el('select');
 packageUnit.className='package-unit';
 packageUnit.setAttribute('aria-label','Package unit for '+item.name);

 const empty=el('option','Size unit');
 empty.value='';
 packageUnit.append(empty);

 for(const value of [
   'count','dozen','lbs','oz','g','kg','ml','l',
   'gallons','cups','tbsp','tsp',
   'cans','boxes','bags','packs','loaves'
 ]){
   const option=el('option',value==='count'?'items':value);
   option.value=value;
   packageUnit.append(option);
 }

 packageUnit.value=state.prices?.[item.id]?.package_unit||'';
 row.append(
   name,price,el('span','per'),unit,
   el('span','Package contains'),
   packageQty,packageUnit
 );
   price.addEventListener('change',()=>{
    row.classList.toggle('missing-price',price.value.trim()==='');
  });
  list.append(row);
 }
 updatePriceFilter();
}
async function savePrices(){
 const rows=[...document.querySelectorAll('.price-row')];

 for(const row of rows){
   row.classList.remove('invalid-price-row');
   row.querySelectorAll('input,select').forEach(field=>{
     field.removeAttribute('aria-invalid');
   });
 }

 function invalid(row,field,error){
   $('price-filter').value='all';
   updatePriceFilter();
   row.classList.add('invalid-price-row');
   field.setAttribute('aria-invalid','true');
   row.scrollIntoView({behavior:'smooth',block:'center'});
   field.focus({preventScroll:true});
   throw new Error(row.querySelector('label').textContent+': '+error);
 }

 for(const row of rows){
   const price=row.querySelector('.price-value');
   const unit=row.querySelector('.price-unit');
   const qty=row.querySelector('.package-quantity');
   const packageUnit=row.querySelector('.package-unit');

   price.value=price.value.trim();
   qty.value=qty.value.trim();

   if(price.value==='')continue;

   if(!/^(?:\d+(?:\.\d{1,2})?|\.\d{1,2})$/.test(price.value)
      || Number(price.value)>100000){
     invalid(row,price,'Enter a valid price with up to two decimal places.');
   }

   if(!unit.value)
     invalid(row,unit,'Select a price unit.');

   if(qty.value!==''){
     if(!/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(qty.value)
        || Number(qty.value)<=0 || Number(qty.value)>1000000){
       invalid(row,qty,'Enter a valid package quantity greater than zero.');
     }

     if(!packageUnit.value)
       invalid(row,packageUnit,'Please select a package unit.');
   }else if(packageUnit.value){
     invalid(row,qty,'Please enter a package quantity.');
   }
 }

 const entries=[...document.querySelectorAll('.price-row')]
 .map(row=>({
   id:row.dataset.id,
   price:row.querySelector('.price-value').value,
   unit:row.querySelector('.price-unit').value,
 package_quantity:row.querySelector('.package-quantity').value,
 package_unit:row.querySelector('.package-unit').value
 }));
 await api('/api/prices',{entries});
 await load(state.start);
 view('prices');
}
async function showHistory(){
 try{historyData=await api('/api/history');view('history');$('saved-menus').replaceChildren();$('draft-menus').replaceChildren();$('revisions').replaceChildren();
 for(const p of state.plans){const row=el('div',undefined,'history-entry');row.append(el('span','Two weeks from '+formatDate(p.start)));const button=el('button','Open menu','text-button');button.onclick=()=>run(async()=>{$('start').value=p.start;await load(p.start);view('planner');});row.append(button);$((p.confirmed_at?'saved-menus':'draft-menus')).append(row);}
 for(const r of historyData.revisions){const row=el('div',undefined,'history-entry'),detail=el('details'),summary=el('summary',formatDate(r.start)+' · '+r.kind+' · '+new Date(r.created).toLocaleString());const list=el('ul');for(const m of r.data){const li=el('li',formatDate(m.date)+' — '+(m.snapshot?.title||m.special));if(m.snapshot){const nested=el('details');nested.append(el('summary','Recipe snapshot'),el('p',m.snapshot.ingredient_text));if(m.snapshot.instructions)nested.append(el('p',m.snapshot.instructions));li.append(nested);}list.append(li);}detail.append(summary,list);row.append(detail);$('revisions').append(row);}
 if(!state.plans.some(p=>p.confirmed_at))
 $('saved-menus').append(el('p','No confirmed menus yet.'));
 if(!state.plans.some(p=>!p.confirmed_at))
 $('draft-menus').append(el('p','No draft menus.'));if(!historyData.revisions.length)$('revisions').append(el('p','No previous versions yet.'));findHistory();
 }catch(e){message(e.message,true);}
}
function findHistory(){const value=$('history-date').value;$('history-result').replaceChildren();if(!value)return;const meal=historyData?.confirmed_meals.find(m=>m.date===value);$('history-result').append(el('p',meal?formatDate(value)+' — '+(meal.snapshot?.title||meal.special):'No saved dinner for this date.'));}
$('login-form').onsubmit=e=>{e.preventDefault();run(async()=>{const result=await api('/api/login',{password:$('password').value});csrf=result.csrf;$('password').value='';await load();});};
$('generate-form').onsubmit=e=>{
 e.preventDefault();
 run(async()=>{
   const start=$('start').value;
   const isSaved=(state.plans||[]).some(p=>p.start===start);

   if(!isSaved){
      if(!(await acknowledgeMissingPrices()))return;
     const amount=Number($('budget-before-generate').value);
     if(!Number.isFinite(amount)||amount<=0)
       throw new Error('Enter a valid budget before generating the menu.');
     await api('/api/generate',{
        start,budget:amount,required:[...requiredMeals]
      });
      requiredMeals.clear();
   }else{
     await api('/api/generate',{start});
   }
   await load(start);
 });
};
$('start').onchange=()=>run(()=>load($('start').value));
$('confirm-menu').onclick=()=>run(async()=>{
 const confirmed=!state.confirmed;
 if(!confirmed && !(await confirmAction(
   'Unconfirm this menu?',
   'These dinners will no longer count toward your rotation.',
   'Unconfirm Menu'
 )))return;
 await api('/api/confirm-menu',{start:state.start,confirmed});
 await load(state.start);
});

$('regenerate').onclick=async()=>{if(await confirmAction('Replace this menu?','This intentionally replaces all 14 dates, including shared dates in overlapping menus. This replaces your current draft. Shopping adjustments for this menu will reset.','Replace & regenerate'))run(async()=>{const amount=Number($('cycle-budget').value);
 if(!Number.isFinite(amount)||amount<=0)
   throw new Error('Enter a valid budget before regenerating.');
 if(!(await acknowledgeMissingPrices()))return;
 await api('/api/generate',{
   start:state.start,replace:true,budget:amount,required:[...requiredMeals]
 });
 requiredMeals.clear();
 await load(state.start);});};
$('season').onchange=()=>run(async()=>{await api('/api/settings',{season:$('season').value});await load(state.start);});
$('recipes-link').onclick=()=>{closeRecipe();view('recipes');};
$('history-link').onclick=showHistory;
$('prices-link').onclick=()=>view('prices');
$('save-prices').onclick=()=>run(savePrices);
$('cycle-budget').onchange=()=>run(async()=>{
 if(!state.saved){
   message('Generate a menu before setting its budget.',true);
   return;
 }
 await api('/api/budget',{
   start:state.start,
   amount:$('cycle-budget').value
 });
 await load(state.start);
});document.querySelectorAll('.back').forEach(b=>b.onclick=()=>view('planner'));
$('new-recipe').onclick=()=>editRecipe();$('cancel-recipe').onclick=closeRecipe;
$('recipe-form').onsubmit=e=>{e.preventDefault();run(async()=>{const data={id:$('recipe-id').value?Number($('recipe-id').value):null,title:$('recipe-title').value,ingredient_text:$('ingredient-text').value,instructions:$('instructions').value,cost:$('cost').value};for(const f of ['taco','crockpot','weekend'])data[f]=$(f).checked;const previous=new Set((state.catalog||[]).map(i=>i.id));
 await api('/api/recipes',data);
 await load(state.start);
 closeRecipe();
 const missing=(state.catalog||[]).filter(i=>
   !previous.has(i.id) && state.prices?.[i.id]?.price==null
 );
 if(missing.length){
   const open=await confirmAction(
     'New ingredients need prices',
     missing.map(i=>i.name).join(', '),
     'Enter Prices'
   );
   if(open){
     $('price-filter').value='missing';
     updatePriceFilter();
     view('prices');
   }
 }});};
$('archive-recipe').onclick=async()=>{if(await confirmAction('Archive this recipe?','It will leave the dinner rotation. Saved dinners and historical recipe snapshots stay available.','Archive recipe'))run(async()=>{await api('/api/archive',{id:Number($('recipe-id').value)});await load(state.start);closeRecipe();});};
$('extra-form').onsubmit=e=>{e.preventDefault();run(async()=>{await changeEdits(edits=>edits.additions.push({id:'manual:'+crypto.randomUUID(),name:$('extra-name').value.trim(),quantity:$('extra-quantity').value.trim()||'amount not specified',category:'Other',checked:false}));$('extra-form').reset();});};
$('copy').onclick=async()=>{const text=[$('shopping-title').textContent];let group='';for(const item of state.groceries.filter(i=>!i.excluded)){if(item.category!==group){group=item.category;text.push('',group);}text.push((item.checked?'[x] ':'[ ] ')+item.name+' — '+item.quantity+(item.note?' ('+item.note+')':''));
 if(item.sources?.length){
   for(const source of item.sources){
     text.push('    For: '+source.recipe+' ('+source.date+') — '+source.ingredient);
   }
 }}try{await navigator.clipboard.writeText(text.join('\n'));message('Shopping list copied.');}catch(e){message('Clipboard unavailable. Use Print to save the shopping list.',true);}};
$('print').onclick=()=>window.print();$('history-date').onchange=findHistory;
$('logout').onclick=()=>run(async()=>{await api('/api/logout',{});csrf='';state=null;showLogin();});
load().then(()=>message('')).catch(e=>{if($('login').hidden)message(e.message,true);});

// Budget input for BEFORE a new menu is generated.
function ensureBudgetBeforeGenerate(){
 const form=$('generate-form');
 if(!form)return;

 let label=$('budget-before-generate-label');
 if(!label){
   label=el('label','Two-week grocery budget ($)');
   label.id='budget-before-generate-label';

   const input=el('input');
   input.id='budget-before-generate';
   input.type='number';
   input.min='0.01';
   input.max='100000';
   input.step='0.01';
   input.inputMode='decimal';
   input.required=true;
   label.append(input);

   const generate=$('generate');
   if(generate && generate.parentNode===form)
     form.insertBefore(label,generate);
   else
     form.append(label);
 }

 label.hidden=!!state.saved;
 const input=$('budget-before-generate');
 input.required=!state.saved;

 if(document.activeElement!==input)
   input.value=String(state.cycle_budget??300);
}
