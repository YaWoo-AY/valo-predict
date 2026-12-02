/** Runs in <head> before the page paints, so there is no flash of the wrong theme:
 *  a saved choice wins, otherwise the device's light/dark setting. Kept out of the client component
 *  file so the server layout can read the string itself. */
export const THEME_SCRIPT = `(function(){try{var t=localStorage.getItem("theme");
if(t!=="light"&&t!=="dark")t=matchMedia("(prefers-color-scheme: light)").matches?"light":"dark";
document.documentElement.dataset.theme=t}catch(e){document.documentElement.dataset.theme="dark"}})()`;
