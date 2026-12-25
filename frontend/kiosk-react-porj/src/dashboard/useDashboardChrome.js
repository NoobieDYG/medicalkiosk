import { useEffect } from 'react';

export function useDashboardChrome(title = 'Staff dashboard') {
  useEffect(() => {
    const previousTitle = document.title;
    document.body.classList.add('dr-app');
    document.title = title;
    return () => {
      document.body.classList.remove('dr-app');
      document.title = previousTitle;
    };
  }, [title]);
}
