import React from 'react';

const variants = {
  primary: 'bg-text-primary text-canvas hover:opacity-85',
  secondary: 'bg-surface text-text-primary border border-border hover:bg-surface-muted active:bg-surface-muted',
  ghost: 'text-text-secondary hover:text-text-primary hover:bg-surface-muted',
  danger: 'bg-danger text-white hover:bg-danger/90 active:bg-danger/80',
  success: 'bg-success text-white hover:bg-success/90 active:bg-success/80',
  outline: 'bg-surface text-text-primary border border-border hover:bg-surface-muted active:bg-surface-muted',
};

const sizes = {
  sm: 'px-3 py-1.5 text-[13px]',
  md: 'px-4 py-2 text-sm',
  lg: 'px-5 py-2.5 text-[15px]',
};

export default function Button({ children, variant = 'primary', size = 'md', className = '', ...props }) {
  return (
    <button
      className={`
        inline-flex items-center justify-center gap-2 font-medium rounded-lg
        transition duration-150 cursor-pointer
        disabled:opacity-50 disabled:cursor-not-allowed
        ${variants[variant] || variants.primary} ${sizes[size] || sizes.md} ${className}
      `}
      {...props}
    >
      {children}
    </button>
  );
}
