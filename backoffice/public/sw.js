// The Office's service worker: browser notifications only (rule AC12,
// D-15.43). It caches nothing and loads nothing. A push carries a title,
// one line and an Office page; a tap opens that page on this site only.
"use strict";

self.addEventListener("push", (event) => {
  let data;
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = {};
  }
  const title = typeof data.title === "string" && data.title ? data.title : "pipridge Office";
  const body = typeof data.body === "string" ? data.body : "";
  const path = typeof data.path === "string" && data.path.startsWith("/") && !data.path.startsWith("//") ? data.path : "/";
  event.waitUntil(
    self.registration.showNotification(title, {
      body,
      icon: "/brand/app-icon.svg",
      data: { path },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const path = event.notification.data && typeof event.notification.data.path === "string" ? event.notification.data.path : "/";
  const target = new URL(path, self.location.origin);
  if (target.origin !== self.location.origin) return;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windows) => {
      for (const w of windows) {
        if (new URL(w.url).origin === self.location.origin && "focus" in w) {
          return w.navigate(target.href).then((c) => (c ? c.focus() : undefined));
        }
      }
      return self.clients.openWindow(target.href);
    }),
  );
});
