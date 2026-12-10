import { DashboardLayout } from '../components/DashboardLayout';
import { ItemReportForm } from '../components/ItemReportForm';

export function ReportLostPage() {
  return (
    <DashboardLayout
      title="Report Lost Item"
      section="Campus Portal"
      primaryAction={{ label: 'View My Reports', to: '/my-reports' }}
    >
      <ItemReportForm mode="lost" />
    </DashboardLayout>
  );
}
