import React, { useState } from 'react';
import { inViewTransition } from '../utils/viewTransition';

/** Brings a page in as it opens. Give it a `key` per page. `fadeOnly` suits full-screen views. */
export default function PageEnter({ as: Tag = 'div', fadeOnly = false, className = '', ...props }) {
  // Pages arriving through a shared-element transition are already moving
  const [enter] = useState(() => (inViewTransition() ? '' : fadeOnly ? 'page-fade' : 'page-in'));
  return <Tag className={`${className} ${enter}`} {...props} />;
}
