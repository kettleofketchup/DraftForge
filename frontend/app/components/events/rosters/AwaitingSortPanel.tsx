import { HoldingPanel, type HoldingPanelProps } from './HoldingPanel';

export function AwaitingSortPanel(props: HoldingPanelProps) {
  return (
    <HoldingPanel
      {...props}
      testId="roster-awaiting-panel"
      countTestId="roster-awaiting-count"
      title="Awaiting sort"
      context="awaiting"
    />
  );
}
