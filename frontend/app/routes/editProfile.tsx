import { useEffect } from 'react';
import { useNavigate } from 'react-router';
import { buildDiscordLoginUrl } from '~/components/navbar/login';
import { Spinner } from '~/components/ui/spinner';
import { profileEditUrl } from '~/components/user/friendId';
import { useUserStore } from '~/store/userStore';

export function meta() {
  return [
    { title: 'Edit Profile' },
    { name: 'description', content: 'Edit your profile' },
  ];
}

// Redirect /edit-profile to /user/{currentUserId}?edit=true
function EditProfileRedirect() {
  const navigate = useNavigate();
  const currentUser = useUserStore((state) => state.currentUser);
  const hasHydrated = useUserStore((state) => state.hasHydrated);
  const status = useUserStore((state) => state.currentUserStatus);

  useEffect(() => {
    if (!hasHydrated) return;
    if (currentUser?.pk) {
      navigate(profileEditUrl(currentUser.pk), { replace: true });
    } else if (status === 'resolved') {
      window.location.replace(buildDiscordLoginUrl('/edit-profile'));
    }
  }, [currentUser, hasHydrated, status, navigate]);

  return (
    <div className="flex justify-center items-center h-screen">
      <Spinner className="size-8" />
    </div>
  );
}

export default EditProfileRedirect;
