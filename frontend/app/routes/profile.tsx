import { useEffect } from 'react';
import { useNavigate } from 'react-router';
import { buildDiscordLoginUrl } from '~/components/navbar/login';
import { Spinner } from '~/components/ui/spinner';
import { useUserStore } from '~/store/userStore';

export function meta() {
  return [
    { title: 'Profile' },
    { name: 'description', content: 'Your profile' },
  ];
}

function ProfileRedirect() {
  const navigate = useNavigate();
  const currentUser = useUserStore((state) => state.currentUser);
  const hasHydrated = useUserStore((state) => state.hasHydrated);
  const status = useUserStore((state) => state.currentUserStatus);

  useEffect(() => {
    if (!hasHydrated) return;
    if (currentUser?.pk) {
      navigate(`/user/${currentUser.pk}`, { replace: true });
    } else if (status === 'resolved') {
      window.location.replace(buildDiscordLoginUrl('/profile'));
    }
  }, [currentUser, hasHydrated, status, navigate]);

  return (
    <div className="flex justify-center items-center h-screen">
      <Spinner className="size-8" />
    </div>
  );
}

export default ProfileRedirect;
