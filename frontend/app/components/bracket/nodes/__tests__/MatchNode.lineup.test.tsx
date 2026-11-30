// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { ReactFlowProvider, type NodeProps } from '@xyflow/react';
import { describe, expect, it } from 'vitest';
import {
  bracketMatch,
  summary,
} from '~/features/game-lineups/__tests__/fixtures';
import type { MatchNodeData } from '../../types';
import { MatchNode } from '../MatchNode';

function renderNode(data: MatchNodeData) {
  const props = {
    id: data.id,
    data,
    selected: false,
  } as unknown as NodeProps & {
    data: MatchNodeData;
  };
  return render(
    <ReactFlowProvider>
      <MatchNode {...props} />
    </ReactFlowProvider>,
  );
}

describe('MatchNode lineup marker', () => {
  it('labels a game played before lineup history as showing current teams', () => {
    renderNode(
      bracketMatch({
        lineup: summary({
          status: 'unknown_pre_rollout',
          version: 0,
          available: false,
          active_revision_id: null,
          radiant: null,
          dire: null,
        }),
      }) as MatchNodeData,
    );
    expect(screen.getByTestId('match-current-teams')).toHaveTextContent(
      'Current teams',
    );
  });

  it('adds no marker to a locked game', () => {
    renderNode(bracketMatch() as MatchNodeData);
    expect(screen.queryByTestId('match-current-teams')).toBeNull();
  });
});
