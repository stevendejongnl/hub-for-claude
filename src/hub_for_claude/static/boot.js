"use strict";

// Runs in the head, before the first paint, so that the theme and the splash screen never flash.

function stored(storage, key) {
  try {
    return storage().getItem(key);
  } catch (problem) {
    return null;
  }
}

// Choices that were saved under the name from before the rename.
function keepOldChoices() {
  for (const choice of ["theme", "editor"]) {
    try {
      const old = localStorage.getItem(`claude-hub-${choice}`);
      if (old === null) continue;
      if (localStorage.getItem(`hub-for-claude-${choice}`) === null) localStorage.setItem(`hub-for-claude-${choice}`, old);
      localStorage.removeItem(`claude-hub-${choice}`);
    } catch (problem) {
      return;
    }
  }
}

function bootPage() {
  keepOldChoices();
  const root = document.documentElement;
  const theme = stored(() => localStorage, "hub-for-claude-theme");
  if (theme && theme !== "auto") root.setAttribute("data-theme", theme);
  // A reload goes straight to the skeletons. Only a new window gets the splash screen.
  if (stored(() => sessionStorage, "hub-for-claude-started")) root.dataset.splash = "skip";
}

bootPage();
