// Avisos al móvil: muestra lo que manda el servidor y abre el coche al tocarlo.
// Sin caché ni modo sin conexión a propósito: los precios no deben salir antiguos.

self.addEventListener("push", (event) => {
  const { title = "CarBargains", body = "", url = "/" } = event.data?.json() ?? {};
  event.waitUntil(
    self.registration.showNotification(title, { body, icon: "/icon-192.png", badge: "/badge.png", data: { url } }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  // Solo páginas de esta web, venga lo que venga en el aviso.
  const target = new URL(event.notification.data?.url ?? "/", self.location.origin);
  event.waitUntil(clients.openWindow(target.origin === self.location.origin ? target.href : "/"));
});
