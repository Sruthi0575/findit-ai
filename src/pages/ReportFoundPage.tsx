import { DashboardLayout } from '../components/DashboardLayout';
import { ItemReportForm } from '../components/ItemReportForm';

export function ReportFoundPage() {
  return (
    <DashboardLayout
      title="Report Found Item"
      section="Campus Portal"
      primaryAction={{ label: 'View AI Matches', to: '/matches' }}
    >
      <ItemReportForm mode="found" />
    </DashboardLayout>
  );
}
