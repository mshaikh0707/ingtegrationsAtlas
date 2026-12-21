import { Moon, Sun } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";

const KEY = "ia-theme";

/** Light or dark, kept in localStorage; index.html applies it before the first paint. */
export function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  const flip = () => {
    const next = !dark;
    document.documentElement.classList.toggle("dark", next);
    try {
      localStorage.setItem(KEY, next ? "dark" : "light");
    } catch {
      // Private windows may refuse storage; the choice then lasts for this page only.
    }
    setDark(next);
  };
  return (
    <Button variant="ghost" size="icon" onClick={flip} aria-label={dark ? "Switch to light" : "Switch to dark"} title={dark ? "Switch to light" : "Switch to dark"}>
      {dark ? <Sun /> : <Moon />}
    </Button>
  );
}
