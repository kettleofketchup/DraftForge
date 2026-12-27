import { BaseEdge, getSmoothStepPath, type EdgeProps } from '@xyflow/react';
import { memo } from 'react';

interface BracketEdgeData {
  isWinnerPath?: boolean;
  isLoserPath?: boolean;
  [key: string]: unknown;
}

export const BracketEdge = memo(
  ({
    id,
    sourceX,
    sourceY,
    targetX,
    targetY,
    sourcePosition,
    targetPosition,
    data,
    style,
  }: EdgeProps & { data?: BracketEdgeData }) => {
    const [edgePath] = getSmoothStepPath({
      sourceX,
      sourceY,
      targetX,
      targetY,
      sourcePosition,
      targetPosition,
      borderRadius: 8,
    });

    return (
      <BaseEdge
        id={id}
        path={edgePath}
        style={{
          ...style,
          strokeWidth: data?.isWinnerPath ? 3 : 2,
          stroke: data?.isWinnerPath
            ? 'var(--bracket-edge-win)'
            : data?.isLoserPath
              ? 'var(--bracket-edge-lose)'
              : 'var(--bracket-edge-idle)',
        }}
      />
    );
  },
);

BracketEdge.displayName = 'BracketEdge';
