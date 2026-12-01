import type { ReactNode } from "react";

/** Inline SVG icons (drawn here, no external assets). Decorative: the label beside them carries the meaning. */
function Svg({ children, className = "" }: { children: ReactNode; className?: string }) {
  return (
    <svg
      className={`icon ${className}`.trim()}
      viewBox="0 0 24 24"
      width="1.25em"
      height="1.25em"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  );
}

type IconProps = { className?: string };

export const TombstoneIcon = ({ className }: IconProps) => (
  <Svg className={className}>
    <path d="M6 21V10a6 6 0 0 1 12 0v11" />
    <path d="M3 21h18" />
    <path d="M12 8v6M9.5 10.5h5" />
  </Svg>
);

export const CogIcon = ({ className }: IconProps) => (
  <Svg className={className}>
    <circle cx="12" cy="12" r="3" />
    <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M18.7 5.3l-2.1 2.1M7.4 16.6l-2.1 2.1" />
  </Svg>
);

export const GithubIcon = ({ className }: IconProps) => (
  <Svg className={className}>
    <path d="M9 19c-4.3 1.4-4.3-2.5-6-3m12 5v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12 12 0 0 0-6.2 0C6.5 2.800 5.400 3.100 5.400 3.100a4.200 4.200 0 0 0-.1 3.200A4.600 4.600 0 0 0 4 9.500c0 4.600 2.700 5.700 5.500 6-.6.600-.6 1.200-.5 2V21" />
  </Svg>
);

export const ArrowLeftIcon = ({ className }: IconProps) => (
  <Svg className={className}>
    <path d="M19 12H5M11 6l-6 6 6 6" />
  </Svg>
);

export const CheckIcon = ({ className }: IconProps) => (
  <Svg className={className}>
    <path d="M5 12.500l4.500 4.500L19 7.500" />
  </Svg>
);

/** Half-risen: a partial resurrection. */
export const HalfMoonIcon = ({ className }: IconProps) => (
  <Svg className={className}>
    <path d="M20 14.500A8 8 0 1 1 9.500 4a6.500 6.500 0 0 0 10.500 10.500z" />
  </Svg>
);

export const SkullIcon = ({ className }: IconProps) => (
  <Svg className={className}>
    <path d="M12 3a8 8 0 0 0-8 8c0 2.500 1.100 4.200 3 5.300V20h10v-3.700c1.900-1.100 3-2.800 3-5.300a8 8 0 0 0-8-8z" />
    <circle cx="9" cy="11.500" r="1.300" />
    <circle cx="15" cy="11.500" r="1.300" />
    <path d="M10.500 20v-2.500M13.500 20v-2.500" />
  </Svg>
);

export const GhostIcon = ({ className }: IconProps) => (
  <Svg className={className}>
    <path d="M5 21V11a7 7 0 0 1 14 0v10l-2.300-2-2.400 2-2.300-2-2.300 2-2.400-2z" />
    <circle cx="9.500" cy="11" r="1" />
    <circle cx="14.500" cy="11" r="1" />
  </Svg>
);

export const BatIcon = ({ className }: IconProps) => (
  <Svg className={className}>
    <path d="M12 8c1-2 2.500-3 4-3l-.5 2.500c2.200.2 4.500 1.500 6 4-1.500-.5-3-.3-4 .8-.7-1-2-1.300-3.200-.6L12 17l-2.300-5.300c-1.200-.7-2.500-.4-3.200.6-1-1.100-2.500-1.300-4-.8 1.500-2.500 3.800-3.800 6-4L8 5c1.500 0 3 1 4 3z" fill="currentColor" stroke="none" />
  </Svg>
);
