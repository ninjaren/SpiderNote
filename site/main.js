// 爬取範圍示範：規則與程式的 app/services/crawler.py 相同（廣度優先、同站、路徑、排除、深度、頁數）
const SITE = {
  path: "/docs/", name: "教學首頁", links: [
    { path: "/docs/install/", name: "安裝教學", links: [
      { path: "/docs/install/windows/", name: "Windows 安裝" },
      { path: "/docs/install/mac/", name: "Mac 安裝" },
    ] },
    { path: "/docs/basics/", name: "基本操作", links: [
      { path: "/docs/basics/export/", name: "匯出檔案", links: [
        { path: "/docs/basics/export/pdf/", name: "PDF 小技巧" },
      ] },
    ] },
    { path: "/docs/draft/intro/", name: "還沒寫完的草稿" },
    { path: "/blog/news/", name: "部落格", links: [
      { path: "/blog/news/2026/", name: "年度回顧" },
    ] },
    { path: "/guide/", host: "other.example", name: "別人的網站" },
  ],
};
const DEPTH_HELP = [
  "只讀起始頁。",
  "再讀從起始頁點一次就能到的頁面。",
  "最多沿著連結走兩步。",
  "最多沿著連結走三步。",
];
const $ = (id) => document.getElementById(id);

function matches(path, rule) {
  if (!rule.includes("*")) return path.includes(rule);
  const parts = rule.split("*").map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  return new RegExp(`^${parts.join(".*")}$`).test(path);
}

function crawl({ depth, pages, stay, exclude }) {
  const why = new Map();
  const queue = [[SITE, 0]];
  let count = 0;
  while (queue.length && count < pages) {
    const [page, level] = queue.shift();
    why.set(page, "讀取");
    count += 1;
    for (const link of page.links ?? []) {
      if (level >= depth) why.set(link, "超過深度");
      else if (link.host) why.set(link, "其他網站");
      else if (stay && !link.path.startsWith(SITE.path)) why.set(link, "路徑之外");
      else if (exclude.some((rule) => matches(link.path, rule))) why.set(link, "符合排除");
      else queue.push([link, level + 1]);
    }
  }
  for (const [page] of queue) why.set(page, "頁數已滿");
  return { why, count };
}

function render() {
  const depth = +$("sim-depth").value;
  const pages = +$("sim-pages").value;
  const { why, count } = crawl({
    depth, pages,
    stay: $("sim-path").checked,
    exclude: $("sim-exclude").value.split(/[,，]/).map((s) => s.trim()).filter(Boolean),
  });
  $("sim-depth-out").value = depth;
  $("sim-pages-out").value = pages;
  $("sim-depth-help").textContent = DEPTH_HELP[depth];
  $("sim-count").textContent = `會讀 ${count} 頁`;

  const build = (page) => {
    const li = document.createElement("li");
    const status = why.get(page) ?? "走不到";
    if (status === "讀取") li.dataset.read = "";
    const node = document.createElement("div");
    node.className = "node";
    for (const [tag, text, cls] of [["i", status, "tag"], ["b", (page.host ?? "") + page.path], ["span", page.name]]) {
      const el = document.createElement(tag);
      el.textContent = text;
      if (cls) { el.className = cls; el.style.fontStyle = "normal"; }
      node.append(el);
    }
    li.append(node);
    if (page.links) {
      const ul = document.createElement("ul");
      ul.append(...page.links.map(build));
      li.append(ul);
    }
    return li;
  };
  $("sim-tree").replaceChildren(build(SITE));
}
$("sim-form").addEventListener("input", render);
$("sim-form").addEventListener("submit", (event) => event.preventDefault());
render();

// 點截圖放大。原圖是兩倍解析度，放大時以實際視窗大小顯示，小螢幕可以拖曳捲動
const zoom = $("zoom");
document.querySelectorAll(".shot").forEach((link) => {
  link.addEventListener("click", (event) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    const small = link.querySelector("img");
    const big = $("zoom-img");
    big.src = link.href;
    big.alt = small.alt;
    big.style.width = `${small.getAttribute("width") / (link.closest(".paper") ? 1 : 2)}px`;
    zoom.showModal();
  });
});
$("zoom-close").addEventListener("click", () => zoom.close());
zoom.addEventListener("click", (event) => { if (event.target.id !== "zoom-img") zoom.close(); });
