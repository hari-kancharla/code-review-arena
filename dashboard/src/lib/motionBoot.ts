/**
 * Inline head script. Turns the reveal styles on before first paint so nothing
 * flashes, with a failsafe that shows everything if the runtime never starts.
 */
export const MOTION_BOOT_SCRIPT = `(function(){var d=document.documentElement;d.dataset.motion="on";setTimeout(function(){if(!("motionReady" in d.dataset)){delete d.dataset.motion}},4000)})();`;
