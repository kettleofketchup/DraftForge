import type { CSSProperties } from 'react';
import type { ToasterProps } from 'sonner';
import { Toaster as Sonner } from 'sonner';
import { brandBg } from '~/components/ui/buttons/styles';

// Sonner's stylesheet sets both on the toast list.
const themeStyle = {
  fontFamily: 'var(--body-font)',
  '--border-radius': 'max(0px, calc(var(--radius) - 2px))',
} as CSSProperties;

const Toaster = ({ style, ...props }: ToasterProps) => {
  // App is always dark mode (see root.tsx), so hardcode dark theme
  return (
    <Sonner
      theme="dark"
      className="toaster group"
      style={{ ...themeStyle, ...style }}
      toastOptions={{
        classNames: {
          // Sonner's theme="dark" applies inline background styles, so we need
          // !important (Tailwind !) to override them with our brand colors.
          toast: `!bg-background ${brandBg} text-foreground-strong border-base-50`,
          success: `!bg-success-surface ${brandBg} text-foreground-strong border-base-50`,
          warning: `!bg-warning-surface ${brandBg} text-foreground-strong border-base-50`,
          closeButton:
            'bg-destructive-fill/50 text-fill-foreground hover:bg-destructive-fill/60 border-destructive/60',
        },
      }}
      {...props}
    />
  );
};

export { Toaster };
