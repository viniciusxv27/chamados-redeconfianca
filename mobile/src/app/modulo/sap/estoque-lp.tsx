import { TelaEstoque } from '@/components/modulos/sap/tela-estoque';

/** Estoque dos centros de LP: só o SUPERADMIN (o servidor recusa os demais). */
export default function EstoqueLp() {
  return <TelaEstoque lp />;
}
