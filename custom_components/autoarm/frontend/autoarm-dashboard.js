// Auto Arm dashboard strategy: the alarm panel and what Auto Arm is doing with it, for anyone, admin or not.
// Built afresh from the alarm panel and Auto Arm's own entities each time it's opened.

const DOMAIN = "autoarm";
const ICON = "mdi:alarm-panel";

const fetchInfo = (hass) =>
  hass.callWS({ type: `${DOMAIN}/dashboard`, language: hass.language });

const domainOf = (entityId) => entityId.split(".")[0];

const tile = (entityId) => ({ type: "tile", entity: entityId });

const heading = (text) => ({ type: "heading", heading: text, heading_style: "subtitle" });

class AutoArmDashboardStrategy extends HTMLElement {
  // Home Assistant 2026.12 and later fill in the title and icon in Add Dashboard from this
  static async getCreateSuggestions(hass) {
    const info = await fetchInfo(hass);
    return { title: info.labels.title, icon: ICON };
  }

  static async generate(_config, hass) {
    const info = await fetchInfo(hass);
    const { labels } = info;
    const panel = info.alarm_panel;
    const view = { type: "sections", max_columns: 2, title: labels.title, icon: ICON, path: DOMAIN };

    if (!panel) {
      return {
        title: labels.title,
        views: [{ ...view, sections: [{ type: "grid", cards: [{ type: "markdown", content: labels.title }] }] }],
      };
    }

    const own = Object.values(hass.entities)
      .filter((entry) => entry.platform === DOMAIN && !entry.hidden)
      .sort((a, b) => a.entity_id.localeCompare(b.entity_id));
    // the switches change Auto Arm's options, which only administrators can do
    const controlDomains = hass.user?.is_admin ? ["switch", "button"] : ["button"];
    const controls = own.filter((entry) => controlDomains.includes(domainOf(entry.entity_id)));
    const diagnostics = own.filter((entry) => entry.entity_category === "diagnostic");
    const sensors = own.filter((entry) => domainOf(entry.entity_id) === "sensor" && !entry.entity_category);
    const lastCalculation = own.find((entry) => entry.translation_key === "last_calculation");

    const badges = [
      { type: "entity", entity: panel, show_name: false, show_state: true, show_icon: true },
      { type: "entity", entity: panel, name: labels.last_change, show_name: true, state_content: "last_changed" },
    ];
    if (lastCalculation) {
      badges.push({ type: "entity", entity: lastCalculation.entity_id, show_name: true });
    }
    if (hass.states["sun.sun"]) {
      badges.push({ type: "entity", entity: "sun.sun", show_name: false });
    }
    // the device and integration pages are only open to administrators
    if (hass.user?.is_admin) {
      if (info.device_id) {
        badges.push({
          type: "shortcut",
          text: labels.device,
          icon: "mdi:devices",
          tap_action: { action: "navigate", navigation_path: `/config/devices/device/${info.device_id}` },
        });
      }
      badges.push({
        type: "shortcut",
        text: labels.integration,
        icon: "mdi:puzzle",
        tap_action: { action: "navigate", navigation_path: `/config/integrations/integration/${DOMAIN}` },
      });
    }
    badges.push({
      type: "shortcut",
      text: labels.help,
      icon: "mdi:help-circle",
      tap_action: { action: "url", url_path: info.help_url },
    });

    const categories = [
      ["control", controls],
      ["diagnostic", diagnostics],
      ["sensor", sensors],
    ].filter(([, entries]) => entries.length);
    const details = categories.flatMap(([category, entries]) => [
      heading(hass.localize(`ui.panel.lovelace.strategy.device.categories.${category}`)),
      ...entries.map((entry) => tile(entry.entity_id)),
    ]);

    const target = { entity_id: [panel] };
    if (info.device_id) {
      target.device_id = [info.device_id];
    }

    return {
      title: labels.title,
      views: [
        {
          ...view,
          badges,
          sections: [
            { type: "grid", cards: [{ type: "alarm-panel", entity: panel }] },
            {
              type: "grid",
              cards: [
                heading(hass.localize("panel.logbook")),
                { type: "logbook", target, hours_to_show: 48 },
              ],
            },
            ...(details.length ? [{ type: "grid", column_span: 2, cards: details }] : []),
          ],
        },
      ],
    };
  }
}

customElements.define(`ll-strategy-dashboard-${DOMAIN}`, AutoArmDashboardStrategy);

window.customStrategies = window.customStrategies || [];
window.customStrategies.push({
  type: DOMAIN,
  strategyType: "dashboard",
  name: "Auto Arm",
  description: "The alarm panel, with what Auto Arm is doing and why",
  documentationURL: "https://autoarm.rhizomatics.org.uk/usage/dashboard/",
});
