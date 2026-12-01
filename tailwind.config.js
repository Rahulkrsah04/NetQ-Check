/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        primary: {
          DEFAULT: '#0F766E',
          hover: '#0D645C',
          50: '#F0FDFA',
          100: '#CCFBF1',
          200: '#99F6E4',
          300: '#5EEAD4',
          400: '#2DD4BF',
          500: '#0F766E',
          600: '#0D645C',
          700: '#115E59',
          800: '#134E4A',
          900: '#0A2927',
        },
        secondary: {
          DEFAULT: '#2563EB',
          50: '#EFF6FF',
          100: '#DBEAFE',
          200: '#BFDBFE',
          500: '#2563EB',
          600: '#1D4ED8',
          700: '#1E40AF',
        },
        navy: {
          DEFAULT: '#142B3B',
          50: '#F1F5F9',
          100: '#E2E8F0',
          200: '#CBD5E1',
          300: '#A8B6C8',
          400: '#526477',
          500: '#2B4659',
          600: '#1D2B3D',
          700: '#142B3B',
          800: '#111C2C',
          900: '#0B1320',
        },
        surface: {
          light: '#FFFFFF',
          dark: '#1D2B3D',
        },
        background: 'var(--bg-main)',
        success: '#16A34A',
        warning: '#D97706',
        error: '#DC2626',
        border: 'var(--color-border)',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
      },
      boxShadow: {
        card: '0 1px 3px rgba(20,43,59,0.08), 0 1px 2px rgba(20,43,59,0.04)',
        'card-hover': '0 4px 12px rgba(20,43,59,0.12), 0 2px 4px rgba(20,43,59,0.06)',
        nav: '0 1px 0 var(--color-border)',
      },
      animation: {
        'fade-in': 'fadeIn 0.25s ease-in-out',
        'slide-up': 'slideUp 0.25s ease-out',
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'spin-slow': 'spin 2s linear infinite',
      },
      keyframes: {
        fadeIn: {
          '0%': { opacity: '0' },
          '100%': { opacity: '1' },
        },
        slideUp: {
          '0%': { opacity: '0', transform: 'translateY(8px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
    },
  },
  plugins: [],
}
