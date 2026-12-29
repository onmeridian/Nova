import React from 'react';

export default function Card({ children, className = '', hover = false, ...props }) {
  return (
    <div className={`panel p-5 ${hover ? 'nova-card' : ''} ${className}`} {...props}>
      {children}
    </div>
  );
}
