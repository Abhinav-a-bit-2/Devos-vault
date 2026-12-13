import { render } from 'preact';
import { App } from './App';
import '../../lib/ui.css';
import './options.css';

render(<App/>, document.getElementById('app')!);
