export default {
  plugins: {
    // Tailwind 4 separou o plugin PostCSS do pacote principal; ele já aplica
    // prefixos modernos, portanto autoprefixer não é mais necessário.
    '@tailwindcss/postcss': {},
  },
};
