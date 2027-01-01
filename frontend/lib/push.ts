import { deletePushSubscription, fetchPushKey, savePushSubscription } from "@/lib/api";

export type PushState = "on" | "off" | "denied" | "install" | "unsupported";

const SERVICE_WORKER = "/sw.js";

function supported(): boolean {
  return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

/** En iPhone y iPad los avisos solo existen con la web añadida a la pantalla de inicio. */
function needsInstall(): boolean {
  const ios = /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.userAgent.includes("Mac") && navigator.maxTouchPoints > 1);
  return ios && !window.matchMedia("(display-mode: standalone)").matches;
}

async function currentSubscription(): Promise<PushSubscription | null> {
  const registration = await navigator.serviceWorker.getRegistration(SERVICE_WORKER);
  return (await registration?.pushManager.getSubscription()) ?? null;
}

export async function pushState(): Promise<PushState> {
  if (!supported()) return needsInstall() ? "install" : "unsupported";
  if (Notification.permission === "denied") return "denied";
  const subscription = await currentSubscription();
  if (!subscription) return "off";
  // El móvil puede ser de otra sesión o el servidor haberlo olvidado: se vuelve a apuntar.
  await savePushSubscription(subscription.toJSON());
  return "on";
}

function decodeKey(key: string): Uint8Array<ArrayBuffer> {
  const raw = window.atob(key.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (char) => char.charCodeAt(0));
}

export async function enablePush(): Promise<PushState> {
  // El permiso se pide lo primero: Safari solo lo concede justo después de tocar el botón.
  if ((await Notification.requestPermission()) !== "granted") {
    return Notification.permission === "denied" ? "denied" : "off";
  }
  await navigator.serviceWorker.register(SERVICE_WORKER);
  const registration = await navigator.serviceWorker.ready;
  const subscription = await registration.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: decodeKey(await fetchPushKey()),
  });
  try {
    await savePushSubscription(subscription.toJSON());
  } catch (error) {
    await subscription.unsubscribe();
    throw error;
  }
  return "on";
}

export async function disablePush(): Promise<void> {
  if (!supported()) return;
  const subscription = await currentSubscription();
  if (!subscription) return;
  await subscription.unsubscribe();
  await deletePushSubscription(subscription.endpoint);
}
