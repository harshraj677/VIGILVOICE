import next from "eslint-config-next/core-web-vitals";
import ts from "eslint-config-next/typescript";

const config = [
  { ignores: ["out/**", ".next/**", "next-env.d.ts", "src/components/ui/**"] },
  ...next,
  ...ts,
];
export default config;
