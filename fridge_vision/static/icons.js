// Product drawings, on a 100 x 100 grid, and how one is chosen from the name then the group.
const ICONS = {
lait:'<path fill="#fff" d="M30 34 40 16h22l10 18v54H30z"/><path fill="#d5def0" d="M60 34 62 16l10 18v54H60z"/><path fill="#3aa655" d="M30 48h30v26H30z"/><path fill="#2c8444" d="M60 48h12v26H60z"/><path fill="#fff" d="M45 53c5 7 7 9 7 12a7 7 0 0 1-14 0c0-3 2-5 7-12z"/><path fill="#3aa655" d="M40 10h22v7H40z"/>',
lardons:'<rect x="14" y="26" width="72" height="50" rx="6" fill="#d83a4b"/><rect x="20" y="42" width="60" height="28" rx="4" fill="#ffd7d2"/><g fill="#e8737a"><rect x="25" y="47" width="14" height="8" rx="2"/><rect x="43" y="46" width="14" height="8" rx="2"/><rect x="61" y="49" width="13" height="8" rx="2"/><rect x="31" y="59" width="15" height="7" rx="2"/><rect x="52" y="59" width="15" height="7" rx="2"/></g><rect x="26" y="31" width="48" height="6" rx="3" fill="#fff"/>',
fromage:'<ellipse cx="50" cy="60" rx="37" ry="24" fill="#d98a1f"/><ellipse cx="50" cy="50" rx="37" ry="24" fill="#ffc64a"/><ellipse cx="50" cy="50" rx="24" ry="15" fill="#fff6dc"/><path d="M36 50h28M41 56h18" stroke="#d98a1f" stroke-width="3" stroke-linecap="round"/>',
tomate:'<circle cx="33" cy="58" r="19" fill="#e23b35"/><circle cx="66" cy="60" r="20" fill="#c92c2c"/><circle cx="50" cy="38" r="18" fill="#f0504a"/><path d="M50 24c-8-3-10 2-14 1 4 5 9 5 14 5s10 0 14-5c-4 1-6-4-14-1zM50 25v-9" stroke="#2f8a45" stroke-width="3" fill="#3aa655"/><circle cx="43" cy="33" r="4" fill="#ff9d94"/>',
coulis:'<path fill="#c92c2c" d="M28 20h44v66H28z"/><path fill="#9f1f22" d="M62 20h10v66H62z"/><rect x="28" y="30" width="34" height="13" fill="#fff"/><circle cx="45" cy="62" r="12" fill="#ff6a5c"/><path d="M39 51q6 5 12 0" stroke="#3aa655" stroke-width="4" fill="none" stroke-linecap="round"/><path fill="#e8e8ee" d="M28 14h44v7H28z"/>',
salade:'<path fill="#2f8a45" d="M50 88C20 84 8 58 18 40c4-12 14-10 18-18 8-9 20-9 28 0 4 8 14 6 18 18 10 18-2 44-32 48z"/><path fill="#63c06f" d="M50 84C32 78 24 58 32 42c6-12 30-12 36 0 8 16 0 36-18 42z"/><path d="M50 80V40m0 22-11-11m11 3 10-9" stroke="#dff5d8" stroke-width="3" stroke-linecap="round"/>',
herbes:'<rect x="18" y="38" width="64" height="46" rx="7" fill="#e6eefb"/><path d="M34 76C28 50 30 34 26 20m18 56c0-26-2-40 2-58m10 58c0-22 4-36 2-54m10 54c2-18 4-30 8-44" stroke="#2f8a45" stroke-width="5" stroke-linecap="round" fill="none"/><rect x="28" y="56" width="44" height="18" rx="3" fill="#fff"/><path d="M34 65h32" stroke="#2f8a45" stroke-width="4"/>',
yaourt:'<path fill="#fff" d="M24 34h52l-7 50H31z"/><path fill="#d5def0" d="M64 34h12l-7 50h-9z"/><path fill="#8d5bd0" d="M27 50h46l-3 18H30z"/><rect x="20" y="26" width="60" height="10" rx="4" fill="#b9c6e0"/>',
bocal:'<rect x="26" y="30" width="48" height="56" rx="9" fill="#dbe8fb"/><path fill="#8fae3c" d="M30 44h40v34a6 6 0 0 1-6 6H36a6 6 0 0 1-6-6z"/><rect x="28" y="16" width="44" height="14" rx="4" fill="#d83a4b"/><rect x="33" y="52" width="34" height="18" rx="3" fill="#fff"/>',
jus:'<path fill="#ff9d2e" d="M34 40c0-8 8-8 8-16h16c0 8 8 8 8 16v42a6 6 0 0 1-6 6H40a6 6 0 0 1-6-6z"/><path fill="#e07f12" d="M58 24c0 8 8 8 8 16v42a6 6 0 0 1-6 6h-6V24z"/><rect x="40" y="12" width="20" height="12" rx="3" fill="#2f8a45"/><rect x="34" y="50" width="32" height="20" fill="#fff"/><circle cx="50" cy="60" r="7" fill="#ff9d2e"/>',
beurre:'<path fill="#ffe27a" d="M14 46 30 32h56v28L70 74H14z"/><path fill="#f3c33c" d="M70 46 86 32v28L70 74z"/><path fill="#fff" d="M38 46 54 32h32v28L70 74H38z"/><path fill="#d5def0" d="M70 46 86 32v28L70 74z"/><path d="M45 56h18M45 64h12" stroke="#3b7dd8" stroke-width="4" stroke-linecap="round"/>',
part:'<path fill="#ffd166" d="M10 56 74 26c10 6 16 16 16 30z"/><path fill="#f4b13a" d="M10 56h80v20H10z"/><path d="M90 56v20M74 26c10 6 16 16 16 30" stroke="#b9772a" stroke-width="5" fill="none" stroke-linecap="round"/><g fill="#d98a1f"><circle cx="34" cy="66" r="5"/><circle cx="62" cy="65" r="4"/><circle cx="64" cy="43" r="5"/></g>',
rape:'<path fill="#ffd166" d="M24 18h52l5 68H19z"/><path fill="#d98a1f" d="M24 18h52l1 9H23z"/><rect x="28" y="36" width="44" height="17" rx="3" fill="#fff"/><path d="m29 64 12 6m4-8 13 3m6-3 8 8M32 77l13-2m7-1 14 5" stroke="#b9772a" stroke-width="4" stroke-linecap="round"/>',
jambon:'<path fill="#f7a8b0" d="M22 30c14-16 46-14 58 4 10 16 4 40-14 48-18 7-42 2-50-14-6-13-4-27 6-38z"/><path fill="#fbd0d3" d="M30 38c10-10 32-9 40 3 7 11 3 27-9 32-13 5-29 1-35-10-4-9-3-18 4-25z"/><circle cx="46" cy="55" r="6" fill="#fff"/><path d="M58 44c6 4 7 12 3 18" stroke="#f08a95" stroke-width="4" fill="none" stroke-linecap="round"/>',
viande:'<path fill="#b3262f" d="M16 52c0-20 20-32 42-28 18 3 28 14 26 28-2 16-14 14-22 20-8 7-18 12-30 6-10-5-16-14-16-26z"/><path fill="#e8606a" d="M24 52c0-14 16-23 33-20 13 3 20 10 19 19-2 10-11 9-18 14-7 6-14 10-23 5-7-4-11-10-11-18z"/><circle cx="43" cy="49" r="8" fill="#fff"/><path d="M58 42c5 1 8 4 8 8" stroke="#ffd7d2" stroke-width="4" fill="none" stroke-linecap="round"/>',
poulet:'<path fill="#c9792b" d="M20 36c8-18 36-20 46-4 8 13 2 28-10 33-12 4-28 3-35-9-4-6-4-13-1-20z"/><path fill="#e79a45" d="M27 38c7-11 25-12 31-2 4 8-1 16-10 18-9 2-18-1-21-7-1-3-1-6 0-9z"/><path d="m60 62 16 16" stroke="#fff" stroke-width="9" stroke-linecap="round"/><circle cx="82" cy="78" r="6" fill="#fff"/><circle cx="76" cy="84" r="6" fill="#fff"/>',
poisson:'<path fill="#6fa8dc" d="M10 50c16-24 44-24 60 0-16 24-44 24-60 0z"/><path fill="#3f7fbf" d="m64 50 26-18v36z"/><path fill="#a9cdf0" d="M14 54c15 13 35 14 50 2-13 15-36 16-50-2z"/><circle cx="25" cy="46" r="4" fill="#17243a"/><path d="M38 38c6 7 6 17 0 24M50 38c5 7 5 17 0 24" stroke="#3f7fbf" stroke-width="3" fill="none"/>',
oeufs:'<ellipse cx="32" cy="46" rx="13" ry="18" fill="#f3cfa5"/><ellipse cx="68" cy="46" rx="13" ry="18" fill="#f3cfa5"/><ellipse cx="50" cy="44" rx="13" ry="18" fill="#ffe2c2"/><path fill="#8d9bb3" d="M12 54h76l-6 26H18z"/><path fill="#b4c0d4" d="M12 54h76l-2 8H14z"/>',
ketchup:'<path fill="#d32f2f" d="M34 38c0-7 6-8 6-14h20c0 6 6 7 6 14v42a8 8 0 0 1-8 8H42a8 8 0 0 1-8-8z"/><path fill="#a81f22" d="M58 24h2c0 6 6 7 6 14v42a8 8 0 0 1-8 8z"/><path fill="#fff" d="M38 10h24v14H38z"/><path fill="#d5def0" d="M55 10h7v14h-7z"/><rect x="34" y="46" width="32" height="24" fill="#fff"/><circle cx="50" cy="58" r="7" fill="#d32f2f"/>',
fruits:'<path fill="#e23b35" d="M50 34c-10-8-30-4-30 18 0 20 14 36 22 36 4 0 5-2 8-2s4 2 8 2c8 0 22-16 22-36 0-22-20-26-30-18z"/><path fill="#ff8a80" d="M30 44c3-5 8-6 11-5-5 2-9 8-9 15-4-2-4-6-2-10z"/><path d="M50 34c0-8 2-14 7-18" stroke="#7a4a22" stroke-width="4" fill="none" stroke-linecap="round"/><path fill="#3aa655" d="M56 24c4-9 13-11 21-8-4 9-13 12-21 8z"/>',
legumes:'<path fill="#f58a2c" d="M38 36c8-6 22 0 24 10 2 8-34 44-42 42s10-46 18-52z"/><path d="m40 48 9 6m-17 8 8 5" stroke="#c9641a" stroke-width="4" stroke-linecap="round"/><path d="M54 36c-4-10-2-18 4-24m0 26c4-10 10-16 20-18M60 42c8-4 16-4 24 0" stroke="#3aa655" stroke-width="6" fill="none" stroke-linecap="round"/>',
plat:'<path fill="#c3cede" d="M12 44h76l-8 36H20z"/><path fill="#95a3ba" d="M20 72h60l-2 8H22z"/><ellipse cx="50" cy="44" rx="38" ry="12" fill="#e3e9f2"/><ellipse cx="50" cy="44" rx="31" ry="8" fill="#e2913b"/><circle cx="40" cy="43" r="4" fill="#3aa655"/><circle cx="56" cy="46" r="4" fill="#d32f2f"/><path d="M38 28c-4-5 4-7 0-13m13 13c-4-5 4-7 0-13m13 13c-4-5 4-7 0-13" stroke="#b9c6e0" stroke-width="4" fill="none" stroke-linecap="round"/>',
eau:'<path fill="#8ecbf5" d="M34 40c0-8 8-8 8-16h16c0 8 8 8 8 16v42a6 6 0 0 1-6 6H40a6 6 0 0 1-6-6z"/><path fill="#5ba9df" d="M58 24c0 8 8 8 8 16v42a6 6 0 0 1-6 6h-5V24z"/><rect x="41" y="12" width="18" height="12" rx="3" fill="#2c6fb5"/><rect x="34" y="48" width="32" height="18" fill="#fff"/><path d="M39 58q5-6 11 0t11 0" stroke="#2c6fb5" stroke-width="3" fill="none"/>',
biere:'<path fill="#7a4a22" d="M36 44c0-9 7-10 7-20h14c0 10 7 11 7 20v38a6 6 0 0 1-6 6H42a6 6 0 0 1-6-6z"/><path fill="#5d3516" d="M57 24c0 10 7 11 7 20v38a6 6 0 0 1-6 6h-4V24z"/><rect x="42" y="12" width="16" height="12" rx="2" fill="#f3c33c"/><rect x="36" y="50" width="28" height="22" fill="#ffe9b0"/><circle cx="50" cy="61" r="6" fill="#d98a1f"/>',
autre:'<path fill="#e2a34b" d="M18 36 50 22l32 14v38L50 88 18 74z"/><path fill="#c5842c" d="M50 50v38l32-14V36z"/><path fill="#f3c47c" d="M18 36 50 22l32 14-32 14z"/>'};
// First match wins: the precise words come before the general ones. Names are compared without accents.
const KINDS = [
  ["plat", "plat (prepare|cuisine)|pizza|quiche|lasagne|gratin|soupe|sandwich|wrap|houmous|taboule"],
  ["rape", "rapee?s?"], ["beurre", "beurre|margarine"], ["oeufs", "oeufs?"],
  ["yaourt", "skyr|yaourts?|yogh?ourts?|petits? suisses?|fromages? (blanc|frais|fouette)|faisselle|cremes?|desserts?|mousse|compotes?|kefir|mascarpone|ricotta"],
  ["ketchup", "ketchup|mayonnaise|mayo|barbecue|sauces?"], ["coulis", "coulis|passata|puree de tomates?|concentre de tomates?"],
  ["bocal", "bocal|cornichons?|confitures?|moutarde|olives?|pesto|capres|miel|pickles"],
  ["lardons", "lardons?|allumettes|bacon"], ["jambon", "jambon|salami|saucisson|chorizo|charcuterie|rosette|mortadelle"],
  ["poulet", "poulet|dinde|volaille|canard|nuggets"],
  ["poisson", "poissons?|saumon|thon|truite|cabillaud|crevettes?|surimi|maquereau|sardines?"],
  ["viande", "viande|steaks?|boeuf|porc|veau|agneau|saucisses?|merguez|hache"],
  ["fromage", "reblochon|camembert|brie|coulommiers|munster|saint nectaire"],
  ["part", "fromages?|comte|emmental|gruyere|parmesan|mozzarella|halloumi|feta|chevre|roquefort|raclette|cheddar|gouda|mimolette|beaufort|morbier|cantal"],
  ["herbes", "herbes?|persil|basilic|menthe|coriandre|ciboulette|aneth"],
  ["salade", "salades?|laitue|chou|epinards?|mache|roquette|endives?"], ["tomate", "tomates?"],
  ["jus", "jus|sodas?|limonade|smoothie|sirop|cola|coca|the glace"], ["eau", "eau"], ["biere", "bieres?|vin|cidre"],
  ["legumes", "legumes?|pommes? de terre|patates?|carottes?|poireaux?|courgettes?|concombre|poivrons?|brocolis?|champignons?|oignons?|radis|celeri|aubergines?|haricots?"],
  ["fruits", "fruits?|pommes?|poires?|fraises?|framboises?|myrtilles?|raisins?|citrons?|oranges?|bananes?|kiwis?|mangue|avocats?"],
  ["lait", "laits?|boissons? (vegetales?|avoine|soja|amande)|avoine|soja|barista"],
].map(([kind, words]) => [kind, new RegExp(`(^|[^a-z])(${words})([^a-z]|$)`)]);
// A name that says nothing still gets something from its own shelf.
const BY_GROUP = { "Produits laitiers": "yaourt", "Viandes et poissons": "viande", "Fruits et légumes": "legumes",
  "Sauces et conserves": "bocal", Boissons: "jus" };
function kind(name, group) {
  const plain = name.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/œ/g, "oe");
  return KINDS.find(([, words]) => words.test(plain))?.[0] || BY_GROUP[group] || "autre";
}
const icon = (name, group) => ICONS[kind(name, group)];
const drawing = (name, group) => `<svg viewBox="0 0 100 100" aria-hidden="true">${icon(name, group)}</svg>`;
