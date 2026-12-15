export const meta = {
  name: 'shop-audit',
  description: 'Audit the shop and verify each finding',
  phases: [
    { title: 'Audit', detail: 'one auditor per area' },
    { title: "Verify" },
  ],
}
phase('Audit')
