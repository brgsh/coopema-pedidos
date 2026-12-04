import type { Metadata } from 'next';
import '../../pedidos/static/pedidos/fontes.css';
import './styles.css';
import './editor.css';
import './financeiro.css';
import '../../pedidos/static/pedidos/modelo-global.css';
import '../../pedidos/static/pedidos/estilo-b-shell.css';
import '../../pedidos/static/pedidos/estilo-b-modulos.css';
import '../../pedidos/static/pedidos/tabelas.css';
import './conferencia.css';
export const metadata: Metadata = { title: 'COOPEMA · Meu trabalho', manifest: '/manifest.webmanifest', robots: { index: false, follow: false } };
export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR"><body>{children}</body></html>;
}
