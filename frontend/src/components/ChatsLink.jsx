import React from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { withViewTransition } from '../utils/viewTransition';

/** A link that carries the logo, compass and prompt box across to the next page (used in and out of Chats). */
export default function ChatsLink({ to, ...props }) {
  const navigate = useNavigate();
  return (
    <Link
      to={to}
      onClick={(e) => {
        // Leave new-tab and new-window clicks to the browser
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        withViewTransition(() => navigate(to));
      }}
      {...props}
    />
  );
}
