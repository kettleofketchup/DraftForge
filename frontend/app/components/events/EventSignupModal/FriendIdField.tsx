'use client';
import { type Control } from 'react-hook-form';
import { GAME_TYPE } from '~/components/game/constants';
import { Badge } from '~/components/ui/badge';
import {
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from '~/components/ui/form';
import { Input } from '~/components/ui/input';
import { friendIdNotFoundHint } from '~/components/user/friendId';
import { FriendIdChangeNote } from '~/components/user/FriendIdChangeNote';

type Props = {
  control: Control;
  gameType?: number;
  notFoundId?: string;
  testId?: string;
  description?: string;
  placeholder?: string;
};

const DOTA_COPY = {
  label: 'Dota 2 Friend ID',
  placeholder: 'Your Friend ID (number from your Dotabuff URL)',
};

const STEAM_COPY = {
  label: 'Steam Friend ID',
  placeholder: 'Your Steam Friend Code (Friends > Add a Friend)',
};

export function FriendIdField({
  control,
  gameType,
  notFoundId,
  testId = 'signup-friend-id',
  description,
  placeholder,
}: Props) {
  const copy = gameType === GAME_TYPE.DOTA2 ? DOTA_COPY : STEAM_COPY;
  return (
    <FormField
      control={control}
      name="steam_account_id"
      render={({ field, fieldState }) => (
        <FormItem>
          <FormLabel>{copy.label}</FormLabel>
          <FormControl>
            <Input
              {...field}
              data-testid={testId}
              inputMode="numeric"
              pattern="[0-9]*"
              placeholder={placeholder ?? copy.placeholder}
            />
          </FormControl>
          {notFoundId && !fieldState.error && (
            <p
              data-testid={`${testId}-not-found-hint`}
              className="text-sm text-warning"
            >
              {friendIdNotFoundHint(notFoundId)}
            </p>
          )}
          {description && <FormDescription>{description}</FormDescription>}
          <FormMessage />
        </FormItem>
      )}
    />
  );
}

type ReadOnlyProps = {
  friendId: string;
  gameType: number;
  userPk?: number;
  verified?: boolean;
  verifiedBy?: string | null;
};

/** The user's stored Friend ID; a signup cannot change it. */
export function FriendIdReadOnly({
  friendId,
  gameType,
  userPk,
  verified,
  verifiedBy,
}: ReadOnlyProps) {
  const copy = gameType === GAME_TYPE.DOTA2 ? DOTA_COPY : STEAM_COPY;
  return (
    <div
      data-testid="signup-prefilled-summary-friend-id"
      className="flex min-h-11 items-center justify-between gap-2 rounded-md border border-border bg-base-200 px-3 py-2"
    >
      <div className="flex items-center gap-2">
        <span className="text-xs text-muted-foreground">{copy.label}</span>
        <Badge variant="secondary">{friendId}</Badge>
      </div>
      <span className="text-xs text-muted-foreground">
        <FriendIdChangeNote
          verified={verified}
          verifiedBy={verifiedBy}
          profilePk={userPk}
          linkTestId="signup-friend-id-profile-link"
        />
      </span>
    </div>
  );
}
