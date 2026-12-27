export const NAV_ITEMS = [
  "Dashboard",
  "Devices",
  "Discovery",
  "Targets",
  "Collection Jobs",
];

export function renderNav(container, activeTab, onSelect) {
  container.innerHTML = "";
  for (const item of NAV_ITEMS) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `nav-btn${item === activeTab ? " active" : ""}`;
    btn.textContent = item;
    btn.addEventListener("click", () => onSelect(item));
    container.appendChild(btn);
  }
}