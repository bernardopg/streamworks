import type { Config } from "tailwindcss";

export default {
  content: [
    "./src/renderer/src/**/*.{ts,tsx,html}",
    "./src/renderer/index.html",
  ],
  theme: {
    screens: {
      xs: "390px",
      sm: "640px",
      md: "768px",
      ipadLandscape: "1024px",
      desktop: "1180px",
      xl: "1280px",
      "2xl": "1536px",
    },
    extend: {
      colors: {
        bg: {
          base: "#07070D",
          surface: "#0D0D1A",
          elevated: "#131328",
          card: "#0F0F22",
          hover: "#1A1A38",
          glass: "rgba(13,13,26,0.85)",
        },
        violet: {
          50: "#F5F0FF",
          100: "#EDE0FF",
          200: "#D9BFFF",
          300: "#C19EFF",
          400: "#A77BFF",
          500: "#8B5CF6",
          600: "#7C3AED",
          700: "#6D28D9",
          800: "#5B21B6",
          900: "#4C1D95",
          950: "#2E1065",
          glow: "rgba(124,58,237,0.35)",
        },
        emerald: {
          50: "#ECFDF5",
          100: "#D1FAE5",
          200: "#A7F3D0",
          300: "#6EE7B7",
          400: "#34D399",
          500: "#10B981",
          600: "#059669",
          700: "#047857",
          800: "#065F46",
          900: "#064E3B",
          glow: "rgba(16,185,129,0.30)",
        },
        ink: {
          50: "#F9FAFB",
          100: "#F3F4F6",
          200: "#E5E7EB",
          300: "#D1D5DB",
          400: "#9CA3AF",
          // Clareado de #6B7280 (4,1:1) para passar AA (4,5:1) sobre o fundo escuro.
          500: "#7D8491",
          600: "#4B5563",
          700: "#374151",
          800: "#1F2937",
          900: "#111827",
        },
      },
      fontFamily: {
        sans: ["var(--font-sans)"],
        display: ["var(--font-display)"],
        mono: ["var(--font-mono)"],
      },
      backgroundImage: {
        "gradient-radial": "radial-gradient(var(--tw-gradient-stops))",
        "hero-overlay":
          "linear-gradient(90deg, rgba(7,7,13,0.95) 0%, rgba(7,7,13,0.7) 50%, rgba(7,7,13,0.1) 100%)",
        "card-overlay":
          "linear-gradient(0deg, rgba(7,7,13,0.95) 0%, rgba(7,7,13,0.5) 60%, transparent 100%)",
        "violet-glow":
          "radial-gradient(ellipse at center, rgba(124,58,237,0.2) 0%, transparent 70%)",
      },
      boxShadow: {
        violet: "0 0 20px rgba(124,58,237,0.4)",
        "violet-sm": "0 0 8px rgba(124,58,237,0.3)",
        emerald: "0 0 20px rgba(16,185,129,0.4)",
        card: "0 4px 24px rgba(0,0,0,0.6)",
        "card-hover": "0 8px 40px rgba(0,0,0,0.8)",
      },
      animation: {
        "fade-in": "fadeIn 0.3s ease-out",
        "slide-up": "slideUp 0.4s cubic-bezier(0.16,1,0.3,1)",
        "scale-in": "scaleIn 0.2s ease-out",
        shimmer: "shimmer 1.8s infinite linear",
        "pulse-violet": "pulseViolet 2s ease-in-out infinite",
      },
      keyframes: {
        fadeIn: {
          "0%": { opacity: "0" },
          "100%": { opacity: "1" },
        },
        slideUp: {
          "0%": { opacity: "0", transform: "translateY(16px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        scaleIn: {
          "0%": { opacity: "0", transform: "scale(0.95)" },
          "100%": { opacity: "1", transform: "scale(1)" },
        },
        shimmer: {
          "0%": { backgroundPosition: "-400px 0" },
          "100%": { backgroundPosition: "400px 0" },
        },
        pulseViolet: {
          "0%, 100%": { boxShadow: "0 0 8px rgba(124,58,237,0.3)" },
          "50%": { boxShadow: "0 0 24px rgba(124,58,237,0.6)" },
        },
      },
    },
  },
  plugins: [],
} satisfies Config;
