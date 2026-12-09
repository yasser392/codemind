"use client";

import { useServerInsertedHTML } from "next/navigation";
import { useRef } from "react";

// Runs before the page paints, so a saved light theme does not flash dark first.
const THEME_SCRIPT = `try{if(localStorage.getItem("codemind-theme")==="light")document.documentElement.classList.remove("dark")}catch(e){}`;

/** Inserts the theme script once into the server HTML. A script written in JSX would
 * work too, but React warns about it in development. */
export function ThemeScript() {
  const inserted = useRef(false);
  useServerInsertedHTML(() => {
    if (inserted.current) return null;
    inserted.current = true;
    return <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />;
  });
  return null;
}
