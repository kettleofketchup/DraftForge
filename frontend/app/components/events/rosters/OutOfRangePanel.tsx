import { HoldingPanel, type HoldingPanelProps } from './HoldingPanel';

export function OutOfRangePanel(props: HoldingPanelProps) {
  return (
    <HoldingPanel
      {...props}
      testId="roster-out-of-range-panel"
      countTestId="roster-out-of-range-count"
      title="Out of range"
      context="out_of_range"
    />
  );
}
