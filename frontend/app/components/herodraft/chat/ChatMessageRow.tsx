import { memo } from 'react';
import { Badge } from '~/components/ui/badge';
import { SecondaryButton } from '~/components/ui/buttons';
import { DisplayName } from '~/components/user/avatar';
import { UserAvatar } from '~/components/user/UserAvatar';
import { cn } from '~/lib/utils';
import { HeroImage, useHeroDraftPresentation } from '../presentation';
import type { ChatMessage } from '../types';
import { isWithdrawal } from './suggestions';

export interface ChatMessageRowProps {
  message: ChatMessage;
  onHeroClick?: (heroId: number) => void;
}

export function ChannelBadge({ channel }: { channel: 'team' | 'all' }) {
  return (
    <Badge
      className={cn(
        'border-transparent px-1.5 text-[10px] font-semibold',
        channel === 'team'
          ? 'bg-info/20 text-info'
          : 'bg-warning/20 text-warning',
      )}
    >
      {channel === 'team' ? 'TEAM' : 'ALL'}
    </Badge>
  );
}

function SuggestionBody({
  message,
  onHeroClick,
}: {
  message: ChatMessage & { hero_id: number };
  onHeroClick?: (heroId: number) => void;
}) {
  const isPick = message.kind === 'suggest_pick';
  const { catalog } = useHeroDraftPresentation();
  const hero = catalog.getHero(message.hero_id);
  const heroName = hero?.name ?? 'Unknown Hero';
  return (
    <SecondaryButton
      size="xs"
      className="gap-1.5 px-1.5"
      onClick={() => onHeroClick?.(message.hero_id)}
      data-testid={`herodraft-chat-suggestion-${message.id}`}
    >
      <span className="opacity-80">suggests</span>
      <Badge
        className={cn(
          'border-transparent px-1.5 text-[10px] font-semibold',
          isPick ? 'bg-pick-surface text-pick' : 'bg-ban-surface text-ban-ink',
        )}
      >
        {isPick ? 'PICK' : 'BAN'}
      </Badge>
      <HeroImage
        hero={hero}
        size="icon"
        decorative
        className="size-5 shrink-0 rounded-sm text-[5px]"
      />
      <span>{heroName}</span>
    </SecondaryButton>
  );
}

function WithdrawalBody({
  message,
}: {
  message: ChatMessage & { hero_id: number };
}) {
  const { catalog } = useHeroDraftPresentation();
  const isPick = message.kind === 'unsuggest_pick';
  return (
    <span
      className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
      data-testid={`herodraft-chat-withdrawal-${message.id}`}
    >
      removed
      <Badge
        className={cn(
          'border-transparent px-1.5 text-[10px] font-semibold opacity-70',
          isPick ? 'bg-pick-surface text-pick' : 'bg-ban-surface text-ban-ink',
        )}
      >
        {isPick ? 'PICK' : 'BAN'}
      </Badge>
      <span className="line-through">
        {catalog.getHero(message.hero_id)?.name ?? 'Unknown Hero'}
      </span>
    </span>
  );
}

export const ChatMessageRow = memo(function ChatMessageRow({
  message,
  onHeroClick,
}: ChatMessageRowProps) {
  const name = DisplayName(message.sender);
  return (
    <div
      className="flex items-start gap-2 px-2 py-1 text-sm"
      data-testid={`herodraft-chat-message-${message.id}`}
      data-channel={message.channel}
      data-kind={message.kind}
      data-hero-id={message.hero_id ?? undefined}
    >
      <ChannelBadge channel={message.channel} />
      <UserAvatar user={message.sender} size="xs" className="shrink-0" />
      <div className="min-w-0 flex-1 break-words">
        <span className="font-semibold">{name}</span>
        {isWithdrawal(message.kind) && message.hero_id !== null ? (
          <>
            {' '}
            <WithdrawalBody
              message={message as ChatMessage & { hero_id: number }}
            />
          </>
        ) : message.kind !== 'text' && message.hero_id !== null ? (
          <>
            {' '}
            <SuggestionBody
              message={message as ChatMessage & { hero_id: number }}
              onHeroClick={onHeroClick}
            />
          </>
        ) : (
          <span className="whitespace-pre-wrap">: {message.body}</span>
        )}
      </div>
    </div>
  );
});
