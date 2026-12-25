import type { Config } from "tailwindcss";

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: { extend: { colors: { brand: "#0B0F19", accent: "#5EEAD4" } } },
  plugins: [],
} satisfies Config;
